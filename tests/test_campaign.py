"""Offline tests for the guarded CPU vs CPU+GPU campaign harness."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from vcfd.campaign.airway_mesh import AIRWAY_LEVELS
from vcfd.campaign.budget import BudgetExceeded, assert_can_start, charge, load_budget
from vcfd.campaign.campaign import plan_runs, run_campaign
from vcfd.campaign.constants import IMAGE, MAX_RUNTIME_SEC, MODES
from vcfd.campaign.fields import (
    developed_pipe_pressure_drop,
    extract_run_metrics,
    parse_phi_log,
    patch_average_scalar,
)
from vcfd.campaign.figures import write_pvbatch_scripts, write_residual_svg, write_timing_svg
from vcfd.campaign.logs import early_stop_reason, parse_check_mesh, parse_solver_log
from vcfd.campaign.modes import (
    apply_mode_dictionaries,
    container_name_for,
    docker_argv,
    set_end_time,
    solve_command,
)
from vcfd.campaign.physics import PhysicsError, assert_campaign_physics
from vcfd.campaign.pipe_mesh import PIPE_LEVELS, render_block_mesh
from vcfd.campaign.results import summarize_runs, write_tables
from vcfd.campaign.runner import remove_run_path, run_one
from vcfd.campaign.studies import get_study
from vcfd.gpu_verify import offload_confirmed

REPO = Path(__file__).resolve().parents[1]
PIPE = REPO / "cases" / "projects" / "laminar-pipe-flow-case2-3d"
SMOKE = REPO / "cases" / "projects" / "laminar-pipe-flow-case2-3d-gpu"
AIRWAY = REPO / "cases" / "projects" / "branching-airway-3d"


def test_pipe_cpu_dictionaries_stay_the_committed_defaults() -> None:
    control = (PIPE / "system" / "controlDict").read_text(encoding="utf-8")
    solution = (PIPE / "system" / "fvSolution").read_text(encoding="utf-8")
    gpu_control = (PIPE / "system" / "controlDict.gpu").read_text(encoding="utf-8")
    gpu_solution = (PIPE / "system" / "fvSolution.gpu").read_text(encoding="utf-8")
    block = (PIPE / "system" / "blockMeshDict").read_text(encoding="utf-8")
    assert "endTime         1000;" in control
    assert "petscFoam" not in control
    assert "GAMG" in solution
    assert "PBiCG" in solution
    assert "aijcusparse" not in solution
    assert "libs            (petscFoam);" in gpu_control
    assert "endTime         2000;" in gpu_control
    assert "mat_type        aijcusparse;" in gpu_solution
    assert "vec_type" not in gpu_solution
    assert "ksp_type        cg;" in gpu_solution
    assert "pc_type         gamg;" in gpu_solution
    assert "ksp_type        bicg;" in gpu_solution
    assert "pc_type         jacobi;" in gpu_solution
    assert "bjacobi" not in gpu_solution
    for project in (
        AIRWAY,
        REPO / "cases" / "projects" / "inhaler-passage-3d",
        SMOKE,
    ):
        other = (project / "system" / "fvSolution.gpu").read_text(encoding="utf-8")
        cpu = (project / "system" / "fvSolution").read_text(encoding="utf-8")
        assert "pc_type         gamg;" in other
        assert "pc_type         jacobi;" in other
        assert "mat_type        aijcusparse;" in other
        assert "vec_type" not in other
        assert "bjacobi" not in other
        assert "GAMG" in cpu
        assert "aijcusparse" not in cpu
    assert block.count("(10 10 100)") == 5
    smoke = (SMOKE / "system" / "controlDict").read_text(encoding="utf-8")
    assert "endTime         20;" in smoke


def test_mesh_ladder_cell_counts() -> None:
    source = (PIPE / "system" / "blockMeshDict").read_text(encoding="utf-8")
    expected = {"50k": 50_000, "100k": 99_710, "300k": 299_700, "1M": 998_730}
    for level in PIPE_LEVELS:
        assert level.cells == expected[level.name]
        rendered = render_block_mesh(source, level)
        token = f"({level.n_side} {level.n_radial} {level.n_axial})"
        assert rendered.count(token) == 5
        assert "wedge" not in rendered.lower()
        assert "type wall;" in rendered


def test_cpu_mode_does_not_swap_gpu_dicts(tmp_path: Path) -> None:
    case = tmp_path / "pipe"
    _copy_system(case)
    apply_mode_dictionaries(case, "cpu-serial")
    solution = (case / "system" / "fvSolution").read_text(encoding="utf-8")
    control = (case / "system" / "controlDict").read_text(encoding="utf-8")
    assert "GAMG" in solution
    assert "aijcusparse" not in solution
    assert "petscFoam" not in control
    apply_mode_dictionaries(case, "cpu-parallel")
    assert "GAMG" in (case / "system" / "fvSolution").read_text(encoding="utf-8")


def test_gpu_mode_swaps_petsc_cuda_dicts(tmp_path: Path) -> None:
    case = tmp_path / "pipe"
    _copy_system(case)
    apply_mode_dictionaries(case, "cpu-gpu")
    set_end_time(case, 2000)
    solution = (case / "system" / "fvSolution").read_text(encoding="utf-8")
    control = (case / "system" / "controlDict").read_text(encoding="utf-8")
    assert "solver          petsc;" in solution
    assert "aijcusparse" in solution
    assert "petscFoam" in control
    assert "endTime         2000;" in control
    # The committed project files stay on the CPU path.
    assert "GAMG" in (PIPE / "system" / "fvSolution").read_text(encoding="utf-8")


def test_docker_argv_cpu_omits_gpus_and_keeps_pr70_fixes(tmp_path: Path) -> None:
    case = tmp_path / "parent" / "pipe"
    case.mkdir(parents=True)
    cpu = docker_argv(case_dir=case, command="simpleFoam", mode="cpu-serial")
    gpu = docker_argv(case_dir=case, command="simpleFoam", mode="cpu-gpu")
    assert "--gpus" not in cpu
    assert "PETSC_OPTIONS" not in " ".join(cpu)
    assert "--gpus" in gpu
    assert "all" in gpu
    assert "PETSC_OPTIONS=-use_gpu_aware_mpi 0" in gpu
    assert "--user" not in cpu
    shell = cpu[-1]
    assert "fi; set -e;" in shell
    assert "set -e; if" not in shell
    assert IMAGE in gpu
    named = docker_argv(
        case_dir=case,
        command="simpleFoam",
        mode="cpu-serial",
        container_name="vcfd-c1-50k-cpu-serial-r1-solve",
    )
    assert "--name" in named
    assert "vcfd-c1-50k-cpu-serial-r1-solve" in named
    assert container_name_for(case, "solve").startswith("vcfd-")
    parallel = solve_command("cpu-parallel")
    assert (
        "mpirun --allow-run-as-root --use-hwthread-cpus -np 4 simpleFoam -parallel"
        in parallel
    )
    assert "decomposePar" in parallel
    assert "reconstructPar" in parallel
    assert "mpirun" not in solve_command("cpu-serial")
    assert "mpirun" not in solve_command("cpu-gpu")


def test_physics_accepts_pipe_and_rejects_empty_patch(tmp_path: Path) -> None:
    facts = assert_campaign_physics(PIPE)
    assert facts["application"] == "simpleFoam"
    bad = tmp_path / "channel"
    _copy_system(bad)
    (bad / "0" / "U").write_text(
        (PIPE / "0" / "U").read_text(encoding="utf-8")
        + "\nfrontAndBack { type empty; }\n",
        encoding="utf-8",
    )
    (bad / "constant" / "turbulenceProperties").write_text(
        (PIPE / "constant" / "turbulenceProperties").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    try:
        assert_campaign_physics(bad)
    except PhysicsError as exc:
        assert "empty" in str(exc)
    else:
        raise AssertionError("empty patch should fail the campaign physics check")


def test_checkmesh_and_divergence_guards() -> None:
    assert parse_check_mesh("    cells: 50000\nMesh OK.\n")["passed"] is True
    assert parse_check_mesh("Failed 2 mesh checks.\n")["passed"] is False
    good = (
        "Time = 1\n"
        "GAMG:  Solving for p, Initial residual = 0.1, Final residual = 0.01\n"
        "Time = 2\n"
        "GAMG:  Solving for p, Initial residual = 0.01, Final residual = 0.001\n"
        "SIMPLE solution converged in 2 iterations\nEnd\n"
    )
    parsed = parse_solver_log(good)
    assert parsed["converged"] is True
    assert parsed["iterations"] == 2
    assert parsed["stop_reason"] is None
    nan_log = "Time = 1\nGAMG:  Solving for p, Initial residual = nan, Final residual = 1\n"
    assert early_stop_reason(nan_log) == "nan_or_inf"
    rise = (
        "Time = 1\nGAMG:  Solving for p, Initial residual = 0.001, Final residual = 0.001\n"
        "Time = 2\nGAMG:  Solving for p, Initial residual = 0.2, Final residual = 0.2\n"
    )
    assert early_stop_reason(rise) == "residual_rise"
    # Live 50k proof: nNonOrthogonalCorrectors 1 solves p twice. The corrector
    # residual at Time = 1 is tiny; the next outer residual is a normal drop.
    corrector = (
        "Time = 1\n"
        "GAMG:  Solving for p, Initial residual = 1, Final residual = 0.04\n"
        "GAMG:  Solving for p, Initial residual = 4.6150466e-09, Final residual = 4e-10\n"
        "DILUPBiCG:  Solving for Ux, Initial residual = 1, Final residual = 0.1\n"
        "Time = 2\n"
        "GAMG:  Solving for p, Initial residual = 0.010758189, Final residual = 0.001\n"
        "GAMG:  Solving for p, Initial residual = 1.2e-09, Final residual = 1e-10\n"
        "DILUPBiCG:  Solving for Ux, Initial residual = 0.2, Final residual = 0.02\n"
    )
    assert early_stop_reason(corrector) is None
    parsed = parse_solver_log(corrector)
    assert parsed["min_residuals"]["p"] == 0.010758189
    genuine = (
        "Time = 1\n"
        "GAMG:  Solving for p, Initial residual = 0.001, Final residual = 0.0001\n"
        "GAMG:  Solving for p, Initial residual = 4.6e-09, Final residual = 4e-10\n"
        "Time = 2\n"
        "GAMG:  Solving for p, Initial residual = 0.2, Final residual = 0.1\n"
    )
    assert early_stop_reason(genuine) == "residual_rise"
    nan_corrector = (
        "Time = 1\n"
        "GAMG:  Solving for p, Initial residual = 0.1, Final residual = 0.01\n"
        "GAMG:  Solving for p, Initial residual = nan, Final residual = 1\n"
    )
    assert early_stop_reason(nan_corrector) == "nan_or_inf"


def test_campaign_budget_stops_without_retry(tmp_path: Path) -> None:
    state = load_budget(tmp_path / "missing.json")
    charge(state, 7199, "almost")
    assert_can_start(state, needed_sec=0.5)
    charge(state, 2, "over")
    assert state["stopped"] is True
    try:
        assert_can_start(state)
    except BudgetExceeded as exc:
        assert "budget" in str(exc).lower()
    else:
        raise AssertionError("budget cap should stop the campaign")


def test_results_table_headline_speedup_uses_parallel_cpu(tmp_path: Path) -> None:
    records = []
    for mode, solve in (("cpu-serial", 40.0), ("cpu-parallel", 20.0), ("cpu-gpu", 10.0)):
        for repeat in (1, 2, 3):
            records.append(
                {
                    "study": "1",
                    "mesh_level": "50k",
                    "cells": 50000,
                    "mode": mode,
                    "repeat": repeat,
                    "mesh_time_sec": 2.0,
                    "solve_time_sec": solve,
                    "iterations": 126,
                    "converged": True,
                    "stop_reason": "converged",
                    "offload_confirmed": True if mode == "cpu-gpu" else None,
                    "peak_gpu_utilization_pct": 80 if mode == "cpu-gpu" else None,
                    "peak_vram_mib": 1024 if mode == "cpu-gpu" else None,
                    "delta_p_pa": 3.3,
                    "u_max_m_s": 1.97,
                }
            )
    summary = summarize_runs(records)
    gpu = next(row for row in summary["rows"] if row["mode"] == "cpu-gpu")
    assert gpu["speedup_vs_cpu_parallel"] == 2.0
    assert gpu["speedup_vs_cpu_serial"] == 4.0
    assert gpu["offload_confirmed"] is True
    assert summary["headline_baseline"] == "cpu-parallel"
    paths = write_tables(summary, tmp_path)
    text = Path(paths["markdown"]).read_text(encoding="utf-8")
    assert "cpu-parallel" in text
    assert "2026-12-23" in text
    write_timing_svg(summary, tmp_path / "timing.svg")
    assert (tmp_path / "timing.svg").is_file()


def test_mock_run_one_cpu_and_gpu(tmp_path: Path) -> None:
    work = tmp_path / "work"
    budget = work / "budget.json"
    cpu = run_one(
        study_id="1",
        mesh_level="50k",
        mode="cpu-serial",
        repeat=1,
        work_root=work,
        budget_path=budget,
        backend="mock",
        repo_root=REPO,
    )
    gpu = run_one(
        study_id="1",
        mesh_level="100k",
        mode="cpu-gpu",
        repeat=1,
        work_root=work,
        budget_path=budget,
        backend="mock",
        repo_root=REPO,
    )
    assert cpu["converged"] is True
    assert cpu["cells"] == 50000
    assert cpu["offload_confirmed"] is None
    cpu_solution = (Path(cpu["case_dir"]) / "system" / "fvSolution").read_text(encoding="utf-8")
    assert "GAMG" in cpu_solution
    assert gpu["converged"] is True
    assert gpu["cells"] == 99710
    assert gpu["offload_confirmed"] is True
    gpu_log = (work / "runs" / Path(gpu["case_dir"]).name / "log.simpleFoam").read_text(
        encoding="utf-8"
    )
    apps = (
        "pid, process_name, used_gpu_memory [MiB]\n"
        "1, simpleFoam, 259 MiB\n"
    )
    assert "aijcusparse" not in gpu_log
    assert offload_confirmed(gpu_log, apps) is True
    assert (PIPE / "system" / "fvSolution").read_text(encoding="utf-8").count("GAMG") == 1
    airway = run_one(
        study_id="2",
        mesh_level="100k",
        mode="cpu-serial",
        repeat=1,
        work_root=work,
        budget_path=budget,
        backend="mock",
        repo_root=REPO,
    )
    assert airway["converged"] is True
    assert airway["project"] == "branching-airway-3d"
    snap = (Path(airway["case_dir"]) / "system" / "snappyHexMeshDict").read_text(encoding="utf-8")
    assert "locationInMesh" in snap
    inhaler = run_one(
        study_id="3",
        mesh_level="100k",
        mode="cpu-serial",
        repeat=1,
        work_root=work,
        budget_path=budget,
        backend="mock",
        repo_root=REPO,
    )
    assert inhaler["converged"] is True
    assert inhaler["project"] == "inhaler-passage-3d"


def test_study_2_and_study_3_are_built() -> None:
    study = get_study("2")
    assert study.project == "branching-airway-3d"
    assert [level.name for level in study.mesh_levels] == ["100k", "300k", "1M"]
    planned = plan_runs("2", repeats=1, mesh_levels=("100k",))
    assert len(planned) == len(MODES)
    inhaler = get_study("3")
    assert inhaler.project == "inhaler-passage-3d"
    planned_inhaler = plan_runs("3", repeats=1, mesh_levels=("100k",))
    assert len(planned_inhaler) == len(MODES)
    planned_pipe = plan_runs("1", repeats=1, mesh_levels=("50k",))
    assert len(planned_pipe) == len(MODES)
    assert MAX_RUNTIME_SEC == 1200


def test_airway_case_physics_and_label() -> None:
    facts = assert_campaign_physics(AIRWAY)
    assert facts["application"] == "simpleFoam"
    readme = (AIRWAY / "README.md").read_text(encoding="utf-8")
    assert "idealized, illustrative geometry" in readme.lower()
    assert "not patient-specific clinical data" in readme.lower()
    control = (AIRWAY / "system" / "controlDict").read_text(encoding="utf-8")
    solution = (AIRWAY / "system" / "fvSolution").read_text(encoding="utf-8")
    assert "GAMG" in solution
    assert "petscFoam" not in control
    assert (AIRWAY / "constant" / "triSurface" / "walls.stl").is_file()
    assert AIRWAY_LEVELS[0].cells > 100_000


def test_mock_campaign_and_wrapper_plan(tmp_path: Path) -> None:
    work = tmp_path / "work"
    results = tmp_path / "results"
    payload = run_campaign(
        study_id="1",
        work_root=work,
        budget_path=work / "budget.json",
        results_dir=results,
        backend="mock",
        repeats=1,
        mesh_levels=("50k",),
        repo_root=REPO,
    )
    assert payload["stop_reason"] is None
    assert len(payload["records"]) == 3
    assert (results / "timing.csv").is_file()
    scripts = write_pvbatch_scripts(results / "pvbatch", "case.foam")
    assert Path(scripts["axial_slice"]).is_file()
    airway_scripts = write_pvbatch_scripts(results / "pvbatch2", "case.foam", study_id="2")
    assert Path(airway_scripts["geometry"]).is_file()
    write_residual_svg(
        "Time = 1\nGAMG:  Solving for p, Initial residual = 0.1, Final residual = 0.01\n",
        results / "residuals.svg",
    )
    plan = subprocess.run(
        ["bash", "scripts/campaign-benchmark.sh", "plan", "--study", "1", "--repeats", "1"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    assert plan.returncode == 0, plan.stderr
    data = json.loads(plan.stdout)
    assert data["image"] == IMAGE
    assert data["max_runtime_sec"] == 1200
    planned_airway = subprocess.run(
        ["bash", "scripts/campaign-benchmark.sh", "plan", "--study", "2", "--repeats", "1"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    assert planned_airway.returncode == 0, planned_airway.stderr
    airway_plan = json.loads(planned_airway.stdout)
    assert airway_plan["project"] == "branching-airway-3d"
    planned_study3 = subprocess.run(
        ["bash", "scripts/campaign-benchmark.sh", "plan", "--study", "3", "--repeats", "1"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    assert planned_study3.returncode == 0, planned_study3.stderr
    assert json.loads(planned_study3.stdout)["project"] == "inhaler-passage-3d"
    stripped = subprocess.run(
        ["bash", "scripts/campaign-benchmark.sh", "plan", "--study", "1", "--repeats", "1"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
        env={
            "PATH": "/usr/bin:/bin",
            "HOME": str(Path.home()),
            "LANG": "C.UTF-8",
        },
    )
    assert stripped.returncode == 0, stripped.stderr
    stripped_data = json.loads(stripped.stdout)
    assert stripped_data["image"] == IMAGE


def test_verify_gpu_solve_still_defaults_to_gpu_swap() -> None:
    script = (REPO / "scripts" / "verify-gpu-solve.sh").read_text(encoding="utf-8")
    assert "apply_gpu_dicts" in script
    assert "fi; set -e;" in script
    assert 'PETSC_OPTS="${PETSC_OPTIONS:--use_gpu_aware_mpi 0}"' in script
    dry = subprocess.run(
        [
            "bash",
            "scripts/verify-gpu-solve.sh",
            "--dry-run",
            "--case",
            str(SMOKE),
            "--image",
            IMAGE,
        ],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    assert dry.returncode == 0, dry.stderr
    assert "--gpus" in dry.stdout


def test_rerun_cleanup_removes_previous_case_dir(tmp_path: Path) -> None:
    leftover = tmp_path / "c1-50k-cpu-serial-r1"
    leftover.mkdir()
    (leftover / "note.txt").write_text("old\n", encoding="utf-8")
    remove_run_path(leftover)
    assert not leftover.exists()


def test_developed_pipe_drop_compares_with_hagen_poiseuille(
    tmp_path: Path, monkeypatch
) -> None:
    case = tmp_path / "pipe"
    case.mkdir()
    (case / "case.yaml").write_text(
        "geometry: circular_pipe_3d\n"
        "dimensions:\n"
        "  radius_m: 0.5\n"
        "  length_m: 10\n"
        "nu: 0.01\n"
        "U_in_m_s: 1.0\n"
        "analytic:\n"
        "  model: hagen_poiseuille\n",
        encoding="utf-8",
    )

    def fake_sample(*_args, **_kwargs):
        return {"p_first": 0.64, "p_last": 0.32, "window_dx": 1.0}

    monkeypatch.setattr("vcfd.campaign.fields.sample_pipe_3d", fake_sample)
    developed = developed_pipe_pressure_drop(case, density=1.0)
    assert developed["delta_p_developed_pa"] == 3.2
    assert developed["delta_p_analytical_pa"] == 3.2
    assert developed["delta_p_developed_rel_error"] == 0.0
    assert developed["developed_window_m"] == [8.0, 9.0]


def test_extract_pressure_drop_and_max_velocity(tmp_path: Path) -> None:
    case = tmp_path / "solved"
    time_dir = case / "126"
    time_dir.mkdir(parents=True)
    (time_dir / "U").write_text(
        "internalField   nonuniform List<vector>\n"
        "2\n"
        "(\n"
        "(1.97 0 0)\n"
        "(0.4 0 0)\n"
        ")\n"
        ";\n",
        encoding="utf-8",
    )
    (time_dir / "p").write_text(
        "internalField   nonuniform List<scalar>\n"
        "2\n"
        "(\n"
        "3.3\n"
        "0.1\n"
        ")\n"
        ";\n"
        "boundaryField\n"
        "{\n"
        "    inlet\n"
        "    {\n"
        "        type            zeroGradient;\n"
        "        value           nonuniform List<scalar>\n"
        "2\n"
        "(\n"
        "3.2\n"
        "3.4\n"
        ")\n"
        ";\n"
        "    }\n"
        "    outlet\n"
        "    {\n"
        "        type            fixedValue;\n"
        "        value           uniform 0;\n"
        "    }\n"
        "    walls\n"
        "    {\n"
        "        type            zeroGradient;\n"
        "    }\n"
        "}\n",
        encoding="utf-8",
    )
    metrics = extract_run_metrics(case)
    assert metrics["metrics_time"] == "126"
    assert metrics["u_max_m_s"] == 1.97
    assert metrics["delta_p_kinematic"] == 3.3
    assert metrics["delta_p_pa"] == 3.3
    assert metrics["delta_p_developed_pa"] is None
    p_text = (time_dir / "p").read_text(encoding="utf-8")
    assert patch_average_scalar(p_text, "inlet") == 3.3
    assert patch_average_scalar(p_text, "outlet") == 0.0
    # zeroGradient inlet with no stored value must use adjacent cell p, not max-min.
    zg = tmp_path / "zerograd"
    tdir = zg / "126"
    tdir.mkdir(parents=True)
    (tdir / "U").write_text(
        "internalField   nonuniform List<vector>\n2\n(\n(1 0 0)\n(1 0 0)\n)\n;\n",
        encoding="utf-8",
    )
    (tdir / "p").write_text(
        "internalField   nonuniform List<scalar>\n"
        "2\n(\n3.3\n0.1\n)\n;\n"
        "boundaryField\n{\n"
        "    inlet { type zeroGradient; }\n"
        "    outlet { type fixedValue; value uniform 0; }\n"
        "}\n",
        encoding="utf-8",
    )
    poly = zg / "constant" / "polyMesh"
    poly.mkdir(parents=True)
    (poly / "owner").write_text("2\n(\n0\n1\n)\n", encoding="utf-8")
    (poly / "boundary").write_text(
        "2\n(\n"
        "    inlet { type patch; nFaces 1; startFace 0; }\n"
        "    outlet { type patch; nFaces 1; startFace 1; }\n"
        ")\n",
        encoding="utf-8",
    )
    zg_metrics = extract_run_metrics(zg)
    assert zg_metrics["delta_p_kinematic"] == 3.3
    assert zg_metrics["delta_p_pa"] == 3.3
    phi = parse_phi_log(
        "surfaceFieldValue inletPhi write:\n"
        "    sum(inlet) of phi = -0.00011778253\n"
        "surfaceFieldValue outletLeftPhi write:\n"
        "    sum(outletLeft) of phi = 5.873807e-05\n"
        "surfaceFieldValue outletRightPhi write:\n"
        "    sum(outletRight) of phi = 5.9110236e-05\n"
    )
    assert phi["flow_split_left"] is not None
    assert abs(phi["flow_split_left"] - 0.5) < 0.01
    assert phi["mass_balance_rel"] is not None
    assert phi["mass_balance_rel"] < 0.01


def _copy_system(case: Path) -> None:
    system = case / "system"
    system.mkdir(parents=True)
    for name in (
        "controlDict",
        "controlDict.gpu",
        "fvSolution",
        "fvSolution.gpu",
        "fvSchemes",
        "blockMeshDict",
        "decomposeParDict",
    ):
        (system / name).write_text(
            (PIPE / "system" / name).read_text(encoding="utf-8"),
            encoding="utf-8",
        )
    (case / "constant").mkdir(exist_ok=True)
    (case / "0").mkdir(exist_ok=True)
    (case / "constant" / "turbulenceProperties").write_text(
        (PIPE / "constant" / "turbulenceProperties").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    (case / "0" / "U").write_text((PIPE / "0" / "U").read_text(encoding="utf-8"), encoding="utf-8")
