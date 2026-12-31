"""Post-processing artifacts, checkMesh log persistence, and mass-flux dictionaries."""

from __future__ import annotations

import json
from pathlib import Path

from vcfd.archive import collect_bundle_files
from vcfd.config import OpenFOAMMode, Settings
from vcfd.mcp_server import server as srv
from vcfd.mcp_server.cases import parse_check_mesh
from vcfd.postprocess import (
    build_run_artifacts,
    parse_continuity_history,
    parse_phi_sums,
    parse_residual_history,
)

REPO = Path(__file__).resolve().parents[1]
TEMPLATES = REPO / "cases" / "templates"
PROJECTS = REPO / "cases" / "projects"

SOLVER_LOG = """\
Time = 1
smoothSolver:  Solving for Ux, Initial residual = 1, Final residual = 0.01, No Iterations 4
smoothSolver:  Solving for Uy, Initial residual = 0.8, Final residual = 0.02, No Iterations 3
GAMG:  Solving for p, Initial residual = 1, Final residual = 0.001, No Iterations 8
GAMG:  Solving for p, Initial residual = 0.1, Final residual = 0.0001, No Iterations 2
time step continuity errors : sum local = 1.0e-05, global = -2.0e-06, cumulative = -2.0e-06
surfaceFieldValue inletPhi write:
    sum(inlet) of phi = -0.10
surfaceFieldValue outletPhi write:
    sum(outlet) of phi = 0.099
Time = 2
smoothSolver:  Solving for Ux, Initial residual = 1.0e-05, Final residual = 1.0e-07, No Iterations 2
smoothSolver:  Solving for Uy, Initial residual = 2.0e-05, Final residual = 1.0e-07, No Iterations 2
GAMG:  Solving for p, Initial residual = 3.0e-05, Final residual = 1.0e-07, No Iterations 3
time step continuity errors : sum local = 2.0e-06, global = 1.0e-07, cumulative = -1.9e-06
surfaceFieldValue inletPhi write:
    sum(inlet) of phi = -0.10
surfaceFieldValue outletPhi write:
    sum(outlet) of phi = 0.1001
SIMPLE solution converged in 2 iterations
End
"""

CHECK_MESH_LOG = """\
Mesh stats
    cells: 1000
    faces: 2200
Max non-orthogonality = 12.5 OK.
Mesh OK.
"""

# OpenFOAM v2506 wording from the archived r4_medium log.checkMesh.
CHECK_MESH_LOG_V2506 = """\
Mesh stats
    cells:            86400
    Mesh non-orthogonality Max: 33.721468 average: 6.8173461
    Non-orthogonality check OK.
Mesh OK.
"""

RADIAL9_P_U = """\
0.0 \t0.36159963 \t1.9822453 \t-4.7181103e-12 \t2.1146963e-13
0.1 \t0.36000000 \t1.9000000 \t0 \t0
0.5 \t0.35000000 \t0.0000000 \t0 \t0
"""


def _setup(tmp_path: Path) -> Settings:
    settings = Settings(
        cases_root=tmp_path / "workspace",
        templates_root=TEMPLATES,
        projects_root=tmp_path / "projects",
        jobs_root=tmp_path / "jobs",
        openfoam_mode=OpenFOAMMode.MOCK,
        max_concurrent_jobs=4,
        default_job_timeout_sec=60,
        auto_open_paraview=False,
    )
    settings.ensure_dirs()
    srv._init(settings)
    return settings


def _write_solved_case(case: Path) -> None:
    case.mkdir(parents=True)
    (case / "system").mkdir()
    (case / "system" / "fvSolution").write_text(
        "SIMPLE\n{\n    residualControl\n    {\n        p    1e-4;\n        U    1e-4;\n    }\n}\n",
        encoding="utf-8",
    )
    (case / "log.simpleFoam").write_text(SOLVER_LOG, encoding="utf-8")
    (case / "log.checkMesh").write_text(CHECK_MESH_LOG, encoding="utf-8")
    (case / "vcfd.json").write_text(
        json.dumps({"name": case.name, "solver": "simpleFoam"}) + "\n",
        encoding="utf-8",
    )


def test_parse_residual_and_continuity_history() -> None:
    residuals = parse_residual_history(SOLVER_LOG)
    assert [row["iteration"] for row in residuals] == [1, 2]
    assert residuals[0]["Ux_initial"] == 1.0
    assert residuals[0]["p_initial"] == 1.0
    assert residuals[0]["p_final"] == 0.001
    assert residuals[1]["Ux_initial"] == 1.0e-05
    continuity = parse_continuity_history(SOLVER_LOG)
    assert continuity[0]["local"] == 1.0e-05
    assert continuity[0]["global"] == -2.0e-06
    assert continuity[1]["cumulative"] == -1.9e-06
    phi = parse_phi_sums(SOLVER_LOG)
    assert phi["inletPhi"]["phi"] == -0.10
    assert phi["outletPhi"]["patch"] == "outlet"


def test_build_run_artifacts_writes_all_files(tmp_path: Path) -> None:
    case = tmp_path / "pipe"
    _write_solved_case(case)
    (case / "validation.json").write_text(
        json.dumps(
            {
                "data": {
                    "points": [
                        {"r": 0.0, "u_numerical": 0.2, "u_analytical": 0.2},
                        {"r": 0.05, "u_numerical": 0.0, "u_analytical": 0.0},
                    ]
                }
            }
        )
        + "\n",
        encoding="utf-8",
    )
    result = build_run_artifacts(case)
    analysis = case / "analysis"
    assert (analysis / "residuals.csv").is_file()
    assert (analysis / "continuity.csv").is_file()
    assert (analysis / "profile.csv").is_file()
    assert (analysis / "mesh_convergence.json").is_file()
    assert (analysis / "residuals.svg").is_file()
    assert (analysis / "profile.svg").is_file()
    residuals = (analysis / "residuals.csv").read_text(encoding="utf-8")
    assert "Ux_initial" in residuals
    assert "iteration" in residuals
    profile = (analysis / "profile.csv").read_text(encoding="utf-8")
    assert "0.2" in profile
    payload = json.loads((analysis / "mesh_convergence.json").read_text(encoding="utf-8"))
    assert payload["check_mesh"]["passed"] is True
    assert payload["check_mesh"]["cells"] == 1000
    assert payload["check_mesh"]["max_non_orthogonality"] == 12.5
    assert payload["converged"] is True
    assert payload["iterations"] == 2
    assert payload["residual_control"]["U"] == 1e-4
    assert payload["residuals_meet_control"] is True
    assert payload["mass_balance"]["inlet_phi"] == -0.10
    assert payload["mass_balance"]["outlet_phi"] == 0.1001
    assert payload["mass_balance"]["relative"] < 0.01
    assert result["written"]["profile_svg"]
    svg = (analysis / "residuals.svg").read_text(encoding="utf-8")
    assert "<svg" in svg


def test_build_run_artifacts_is_safe_when_inputs_are_missing(tmp_path: Path) -> None:
    case = tmp_path / "empty"
    case.mkdir()
    result = build_run_artifacts(case)
    analysis = case / "analysis"
    assert (analysis / "residuals.csv").is_file()
    assert (analysis / "continuity.csv").is_file()
    assert not (analysis / "profile.csv").exists()
    assert (analysis / "mesh_convergence.json").is_file()
    assert (analysis / "residuals.svg").is_file()
    assert not (analysis / "profile.svg").exists()
    payload = json.loads((analysis / "mesh_convergence.json").read_text(encoding="utf-8"))
    assert payload["check_mesh"]["present"] is False
    assert payload["mass_balance"]["inlet_phi"] is None
    assert payload["iterations"] is None
    assert result["notes"]
    assert result["profile_rows"] == 0
    assert result["written"]["profile_csv"] is None
    assert any("profile.csv was not written" in note for note in result["notes"])
    second = build_run_artifacts(case)
    assert second["written"]["residuals_csv"] == result["written"]["residuals_csv"]


def test_profile_from_radial_bins_and_figures_csv(tmp_path: Path) -> None:
    case = tmp_path / "bins"
    case.mkdir()
    (case / "validation.json").write_text(
        json.dumps({"data": {"radial_bins": [{"r_mean": 0.1, "u_mean": 1.5}]}}) + "\n",
        encoding="utf-8",
    )
    build_run_artifacts(case)
    text = (case / "analysis" / "profile.csv").read_text(encoding="utf-8")
    assert "1.5" in text

    other = tmp_path / "figs"
    other.mkdir()
    figures = other / "figures"
    figures.mkdir()
    (figures / "view_U_profile.csv").write_text(
        "arc_length,U\n0.0,0.1\n1.0,0.2\n", encoding="utf-8"
    )
    build_run_artifacts(other)
    profile = (other / "analysis" / "profile.csv").read_text(encoding="utf-8")
    assert "0.2" in profile
    assert (other / "analysis" / "profile.svg").is_file()


def test_mass_balance_ignores_pressure_averages_beside_phi(tmp_path: Path) -> None:
    case = tmp_path / "elbow_flux"
    case.mkdir()
    files = {
        "inletPhi": "# Region type : patch inlet\n# Time sum(phi)\n960 -0.0208468479\n",
        "outletPhi": "# Region type : patch outlet\n# Time sum(phi)\n960 0.0208468479\n",
        "inletP": "# Region type : patch inlet\n# Time areaAverage(p)\n960 9725.30617\n",
        "outletP": "# Region type : patch outlet\n# Time areaAverage(p)\n960 0.0\n",
    }
    for name, text in files.items():
        dest = case / "postProcessing" / name / "0"
        dest.mkdir(parents=True)
        (dest / "surfaceFieldValue.dat").write_text(text, encoding="utf-8")
    payload = build_run_artifacts(case)
    mass = payload["mass_balance"]
    assert mass["source"] == "postProcessing"
    assert mass["inlet_phi"] == -0.0208468479
    assert mass["outlet_phi"] == 0.0208468479
    assert mass["relative"] == 0.0
    assert "inletP" not in (mass.get("samples") or {})
    assert "outletP" not in (mass.get("samples") or {})


def test_mass_balance_from_postprocessing(tmp_path: Path) -> None:
    case = tmp_path / "post"
    case.mkdir()
    inlet = case / "postProcessing" / "inMassFlow" / "0"
    outlet = case / "postProcessing" / "outMassFlow" / "0"
    inlet.mkdir(parents=True)
    outlet.mkdir(parents=True)
    (inlet / "surfaceFieldValue.dat").write_text(
        "# Region type : patch inlet\n# Time sum(phi)\n1 -0.25\n2 -0.25\n",
        encoding="utf-8",
    )
    (outlet / "surfaceFieldValue.dat").write_text(
        "# Region type : patch outlet\n# Time sum(phi)\n1 0.25\n2 0.249\n",
        encoding="utf-8",
    )
    build_run_artifacts(case)
    payload = json.loads((case / "analysis" / "mesh_convergence.json").read_text(encoding="utf-8"))
    mass = payload["mass_balance"]
    assert mass["source"] == "postProcessing"
    assert mass["inlet_phi"] == -0.25
    assert mass["outlet_phi"] == 0.249
    assert mass["relative"] is not None


def test_check_mesh_writes_log_and_returns_path(tmp_path: Path) -> None:
    _setup(tmp_path)
    created = srv.create_case(
        name="pipe_demo",
        template="hagen_poiseuille",
        classification="public_demo",
    )
    assert created["success"] is True
    meshed = srv.generate_mesh(case_name="pipe_demo")
    assert meshed["success"] is True
    checked = srv.check_mesh(case_name="pipe_demo")
    assert checked["success"] is True
    log_path = Path(checked["data"]["log_path"])
    assert log_path.name == "log.checkMesh"
    assert log_path.is_file()
    text = log_path.read_text(encoding="utf-8")
    assert "mock checkMesh" in text
    assert "Mesh OK" in text
    assert checked["data"]["cells"] == 400


def test_archive_allow_list_includes_checkmesh_log(tmp_path: Path) -> None:
    case = tmp_path / "case"
    _write_solved_case(case)
    planned, _skipped = collect_bundle_files(case)
    names = {item.relative for item in planned}
    assert "log.checkMesh" in names
    assert "log.simpleFoam" in names


def test_templates_use_surface_field_value() -> None:
    control_dicts = sorted(TEMPLATES.glob("*/system/controlDict"))
    assert control_dicts
    for path in control_dicts:
        text = path.read_text(encoding="utf-8")
        assert "surfaceRegion" not in text
        assert "type            surfaceFieldValue;" in text
        assert "libs            (fieldFunctionObjects);" in text
        assert "operation       sum;" in text
        assert "fields          (phi);" in text
        assert "writeFields     false;" in text
        assert "regionType      patch;" in text
        assert "name            inlet;" in text
        assert "name            outlet;" in text


def test_live_project_controldicts_have_no_surface_region() -> None:
    paths = list(PROJECTS.glob("*/system/controlDict")) + list(
        PROJECTS.glob("*/system/controlDict.gpu")
    )
    assert paths
    for path in paths:
        text = path.read_text(encoding="utf-8")
        assert "surfaceRegion" not in text, path


def test_historical_results_keep_legacy_surface_region() -> None:
    archived = PROJECTS / "laminar-pipe-flow-case2" / "results" / "2026-12-16_voice_run"
    log = (archived / "log.simpleFoam").read_text(encoding="utf-8")
    assert "Unknown function type surfaceRegion" in log


def test_mcp_build_run_artifacts_and_path_jail(tmp_path: Path) -> None:
    settings = _setup(tmp_path)
    missing = srv.build_run_artifacts(case_name="no_such_case")
    assert missing["success"] is False
    bad = srv.build_run_artifacts(case_name="../escape")
    assert bad["success"] is False

    case = settings.cases_root / "solved"
    _write_solved_case(case)
    result = srv.build_run_artifacts(case_name="solved")
    assert result["success"] is True
    assert (case / "analysis" / "residuals.csv").is_file()
    assert result["data"]["iterations"] == 2
    assert result["data"]["mass_balance"]["relative"] < 0.01
    assert "analysis" in result["summary"]
    assert "profile.csv was not written" in result["summary"]
    assert not (case / "analysis" / "profile.csv").exists()


def test_mcp_build_run_artifacts_uses_job_log(tmp_path: Path) -> None:
    _setup(tmp_path)
    assert srv.create_case(
        name="pipe_demo",
        template="hagen_poiseuille",
        classification="public_demo",
    )["success"]
    assert srv.generate_mesh(case_name="pipe_demo")["success"]
    started = srv.start_solver(case_name="pipe_demo")
    assert started["success"] is True
    import time

    for _ in range(50):
        status = srv.get_job_status(job_id=started["job_id"])
        if status["data"].get("state") in {"finished", "failed", "stopped"}:
            break
        time.sleep(0.05)
    case = tmp_path / "workspace" / "pipe_demo"
    assert not (case / "log.simpleFoam").exists()
    built = srv.build_run_artifacts(case_name="pipe_demo")
    assert built["success"] is True
    assert (case / "log.simpleFoam").is_file()
    residuals = (case / "analysis" / "residuals.csv").read_text(encoding="utf-8")
    assert "Ux_initial" in residuals


def test_parse_check_mesh_reads_v2506_non_orthogonality() -> None:
    parsed = parse_check_mesh(CHECK_MESH_LOG_V2506)
    assert parsed["cells"] == 86400
    assert parsed["max_non_orthogonality"] == 33.721468
    assert parsed["mesh_ok"] is True
    legacy = parse_check_mesh(CHECK_MESH_LOG)
    assert legacy["max_non_orthogonality"] == 12.5


def test_build_run_artifacts_reads_v2506_checkmesh_log(tmp_path: Path) -> None:
    case = tmp_path / "r4"
    case.mkdir()
    (case / "log.checkMesh").write_text(CHECK_MESH_LOG_V2506, encoding="utf-8")
    build_run_artifacts(case)
    payload = json.loads((case / "analysis" / "mesh_convergence.json").read_text(encoding="utf-8"))
    assert payload["check_mesh"]["max_non_orthogonality"] == 33.721468
    assert payload["check_mesh"]["cells"] == 86400


def test_profile_from_validation_summary_when_validation_json_is_absent(tmp_path: Path) -> None:
    case = tmp_path / "r4_summary"
    case.mkdir()
    (case / "validation_summary.json").write_text(
        json.dumps(
            {
                "schema": "vcfd.validation_summary.v1",
                "n_points": 17280,
                "radial_profile": [
                    {"r": 0.02946, "u": 1.98758, "u_analytical": 1.99306, "n_cells": 96},
                    {"r": 0.07338, "u": 1.95088, "u_analytical": 1.95692, "n_cells": 288},
                ],
            }
        )
        + "\n",
        encoding="utf-8",
    )
    result = build_run_artifacts(case)
    profile = (case / "analysis" / "profile.csv").read_text(encoding="utf-8")
    assert "1.98758" in profile
    assert result["profile_rows"] == 2
    payload = json.loads((case / "analysis" / "mesh_convergence.json").read_text(encoding="utf-8"))
    assert payload["profile_source"] == "validation_summary.json"


def test_profile_from_latest_radial_sample_uses_ux_not_pressure(tmp_path: Path) -> None:
    case = tmp_path / "radial"
    older = case / "postProcessing" / "axisAndRadii" / "100"
    latest = case / "postProcessing" / "axisAndRadii" / "336"
    older.mkdir(parents=True)
    latest.mkdir(parents=True)
    (older / "radial9_p_U.xy").write_text(
        "0.0 0.9 0.1 0 0\n0.5 0.8 0.0 0 0\n", encoding="utf-8"
    )
    (latest / "radial7_p_U.xy").write_text(RADIAL9_P_U, encoding="utf-8")
    (latest / "radial9_p_U.xy").write_text(RADIAL9_P_U, encoding="utf-8")
    result = build_run_artifacts(case)
    profile = (case / "analysis" / "profile.csv").read_text(encoding="utf-8")
    assert "1.9822453" in profile
    assert "0.36159963" not in profile
    assert result["profile_rows"] == 3
    payload = json.loads((case / "analysis" / "mesh_convergence.json").read_text(encoding="utf-8"))
    assert payload["profile_source"] == "postProcessing/axisAndRadii/336/radial9_p_U.xy"


def test_large_validation_json_still_yields_profile_rows(tmp_path: Path) -> None:
    case = tmp_path / "large"
    case.mkdir()
    points = [
        {"r": 0.01 * index, "u_numerical": 2.0 - 0.01 * index, "u_analytical": 2.0}
        for index in range(40)
    ]
    payload = {"data": {"points": points, "radial_bins": [{"r_mean": 0.1, "u_mean": 1.5}]}}
    # Pad so the file is larger than the archive 2 MB cap, matching r2/r4.
    payload["data"]["pad"] = "x" * (2 * 1024 * 1024)
    (case / "validation.json").write_text(json.dumps(payload) + "\n", encoding="utf-8")
    assert (case / "validation.json").stat().st_size > 2 * 1024 * 1024
    result = build_run_artifacts(case)
    assert result["profile_rows"] == 40
    profile = (case / "analysis" / "profile.csv").read_text(encoding="utf-8")
    assert profile.splitlines()[0] == "x,u,u_analytical"
    assert len(profile.splitlines()) == 41
