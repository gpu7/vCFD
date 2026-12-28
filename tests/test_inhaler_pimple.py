"""Laminar pimpleFoam inhaler project and mock voice-workflow path."""

from __future__ import annotations

import json
import time
from pathlib import Path

from vcfd.config import OpenFOAMMode, Settings
from vcfd.mcp_server import server as srv
from vcfd.mcp_server.case_spec import read_control_dict_application
from vcfd.mcp_server.remote_gpu import apply_gpu_dictionaries
from vcfd.mcp_server.snappy import mesh_commands, require_snappy_surfaces

REPO = Path(__file__).resolve().parents[1]
PROJECT = REPO / "cases" / "projects" / "inhaler-passage-3d-pimple"
DEMOS = json.loads((REPO / "cases" / "public_demos.json").read_text(encoding="utf-8"))


def _setup(tmp_path: Path) -> Settings:
    settings = Settings(
        cases_root=tmp_path / "workspace",
        templates_root=REPO / "cases" / "templates",
        projects_root=REPO / "cases" / "projects",
        jobs_root=tmp_path / "jobs",
        openfoam_mode=OpenFOAMMode.MOCK,
        max_concurrent_jobs=4,
        default_job_timeout_sec=60,
        auto_open_paraview=False,
    )
    settings.ensure_dirs()
    srv._init(settings)
    return settings


def _wait(job_id: str) -> dict:
    status = srv.get_job_status(job_id=job_id)
    for _ in range(50):
        status = srv.get_job_status(job_id=job_id)
        if status["data"].get("state") in {"finished", "failed", "stopped"}:
            break
        time.sleep(0.05)
    return status


def test_pimple_project_is_an_approved_public_demo() -> None:
    assert "inhaler-passage-3d-pimple" in DEMOS["projects"]
    meta = json.loads((PROJECT / "vcfd.json").read_text(encoding="utf-8"))
    assert meta["classification"] == "public_demo"
    assert meta["approved_public"] is True
    assert meta["solver"] == "pimpleFoam"
    assert read_control_dict_application(PROJECT) == "pimpleFoam"
    readme = (REPO / "cases" / "projects" / "README.md").read_text(encoding="utf-8")
    assert "inhaler-passage-3d-pimple" in readme


def test_pimple_dictionaries_match_transient_setup() -> None:
    control = (PROJECT / "system" / "controlDict").read_text(encoding="utf-8")
    gpu_control = (PROJECT / "system" / "controlDict.gpu").read_text(encoding="utf-8")
    schemes = (PROJECT / "system" / "fvSchemes").read_text(encoding="utf-8")
    solution = (PROJECT / "system" / "fvSolution").read_text(encoding="utf-8")
    gpu_solution = (PROJECT / "system" / "fvSolution.gpu").read_text(encoding="utf-8")
    turb = (PROJECT / "constant" / "turbulenceProperties").read_text(encoding="utf-8")

    assert "application     pimpleFoam;" in control
    assert "endTime         0.4;" in control
    assert "deltaT          1e-5;" in control
    assert "adjustTimeStep  yes;" in control
    assert "maxCo           1.0;" in control
    assert "maxDeltaT       1e-3;" in control
    assert "writeControl    adjustableRunTime;" in control
    assert "writeInterval   0.02;" in control
    assert "inletLeftP" in control
    assert "outletP" in control
    assert "petscFoam" not in control

    assert "application     pimpleFoam;" in gpu_control
    assert "libs            (petscFoam);" in gpu_control
    assert "endTime         0.4;" in gpu_control

    assert "default         Euler;" in schemes
    assert "steadyState" not in schemes
    assert "div(phi,U)" in schemes

    assert "PIMPLE" in solution
    assert "nOuterCorrectors 2;" in solution
    assert "nCorrectors     2;" in solution
    assert "nNonOrthogonalCorrectors 1;" in solution
    assert "pFinal" in solution
    assert "UFinal" in solution
    assert '"(U|p)"' in solution
    assert '"(U|p)Final"' in solution
    assert "SIMPLE" not in solution
    assert "GAMG" in solution

    assert "PIMPLE" in gpu_solution
    assert "pFinal" in gpu_solution
    assert "UFinal" in gpu_solution
    assert "solver          petsc;" in gpu_solution
    assert "mat_type        aijcusparse;" in gpu_solution
    assert "simulationType laminar;" in turb
    assert (PROJECT / "cad" / "inhaler-passage.step").is_file()
    assert (PROJECT / "constant" / "triSurface" / "walls.stl").is_file()
    assert (PROJECT / "system" / "snappyHexMeshDict").is_file()
    assert (PROJECT / "0" / "U").is_file()
    assert (PROJECT / "0" / "p").is_file()


def test_pimple_voice_workflow_mock(tmp_path: Path) -> None:
    _setup(tmp_path)
    created = srv.create_case(
        name="inhaler_pimple",
        project="inhaler-passage-3d-pimple",
        classification="public_demo",
    )
    assert created["success"] is True
    assert created["data"]["solver"] == "pimpleFoam"
    assert "pimpleFoam" in created["summary"]

    case = tmp_path / "workspace" / "inhaler_pimple"
    assert require_snappy_surfaces(case) == [
        "inletLeft.stl",
        "inletRight.stl",
        "outlet.stl",
        "walls.stl",
    ]
    assert mesh_commands(case) == [["blockMesh"], ["snappyHexMesh", "-overwrite"]]

    meshed = srv.generate_mesh(case_name="inhaler_pimple", mesher="snappyHexMesh")
    assert meshed["success"] is True
    assert meshed["data"]["snappy"] is True
    assert meshed["data"]["steps"] == ["blockMesh", "snappyHexMesh -overwrite"]

    checked = srv.check_mesh(case_name="inhaler_pimple")
    assert checked["success"] is True

    started = srv.start_solver(case_name="inhaler_pimple", backend="local")
    assert started["success"] is True
    assert started["data"]["meta"]["solver"] == "pimpleFoam"
    assert _wait(started["job_id"])["data"]["state"] == "finished"

    summary = srv.summarize_results(case_name="inhaler_pimple")
    assert summary["success"] is True
    assert "latest time" in summary["summary"]


def test_pimple_gpu_dictionaries_install(tmp_path: Path) -> None:
    _setup(tmp_path)
    created = srv.create_case(
        name="inhaler_gpu",
        project="inhaler-passage-3d-pimple",
        classification="public_demo",
    )
    assert created["success"] is True
    case = tmp_path / "workspace" / "inhaler_gpu"
    warnings = apply_gpu_dictionaries(case)
    assert warnings == []
    control = (case / "system" / "controlDict").read_text(encoding="utf-8")
    solution = (case / "system" / "fvSolution").read_text(encoding="utf-8")
    assert "pimpleFoam" in control
    assert "petscFoam" in control
    assert "pFinal" in solution
    assert "UFinal" in solution
    assert "aijcusparse" in solution
    assert "PIMPLE" in solution


def test_gpu_fallback_adds_pimple_final_solvers(tmp_path: Path) -> None:
    case = tmp_path / "pimple_fallback"
    system = case / "system"
    system.mkdir(parents=True)
    (system / "controlDict").write_text(
        "application     pimpleFoam;\n",
        encoding="utf-8",
    )
    (system / "fvSolution").write_text(
        (PROJECT / "system" / "fvSolution").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    warnings = apply_gpu_dictionaries(case)
    assert warnings
    solution = (system / "fvSolution").read_text(encoding="utf-8")
    control = (system / "controlDict").read_text(encoding="utf-8")
    assert "petscFoam" in control
    assert "pFinal" in solution
    assert "UFinal" in solution
    assert "aijcusparse" in solution
    assert "PIMPLE" in solution
