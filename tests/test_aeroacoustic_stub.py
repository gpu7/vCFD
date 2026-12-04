"""Cylinder Curle stub and solver timeout clamp. Mock OpenFOAM only."""

import time
from pathlib import Path

from vcfd.config import OpenFOAMMode, OpenFOAMRuntime, Settings, clamp_job_timeout
from vcfd.mcp_server import server as srv
from vcfd.mcp_server.cases import create_case_from_template, list_templates

REPO = Path(__file__).resolve().parents[1]
TEMPLATES = REPO / "cases" / "templates"


def _setup(tmp_path: Path, **overrides: object) -> Settings:
    settings = Settings(
        cases_root=tmp_path / "workspace",
        templates_root=TEMPLATES,
        jobs_root=tmp_path / "jobs",
        openfoam_mode=OpenFOAMMode.MOCK,
        max_concurrent_jobs=4,
        default_job_timeout_sec=3600,
        **overrides,
    )
    settings.ensure_dirs()
    srv._init(settings)
    return settings


def test_both_templates_are_listed() -> None:
    names = list_templates(TEMPLATES)
    assert "hagen_poiseuille" in names
    assert "cylinder_aeroacoustic" in names


def test_hagen_template_is_unchanged() -> None:
    control = (TEMPLATES / "hagen_poiseuille" / "system" / "controlDict").read_text(
        encoding="utf-8"
    )
    assert "simpleFoam" in control
    assert "Curle" not in control
    assert "pimpleFoam" not in control


def test_cylinder_stub_copies_curle_and_pimple(tmp_path: Path) -> None:
    cases_root = tmp_path / "workspace"
    cases_root.mkdir()
    case = create_case_from_template(
        cases_root, TEMPLATES, "cyl1", "cylinder_aeroacoustic"
    )
    control = (case / "system" / "controlDict").read_text(encoding="utf-8")
    assert "pimpleFoam" in control
    assert "type            Curle" in control
    assert "fieldFunctionObjects" in control
    assert "endTime         0.01" in control
    meta = (case / "vcfd.json").read_text(encoding="utf-8")
    assert "pimpleFoam" in meta
    assert "square_obstacle_stand_in" in meta


def test_clamp_job_timeout() -> None:
    assert clamp_job_timeout(None, 3600) == 3600
    assert clamp_job_timeout(30, 3600) == 60
    assert clamp_job_timeout(90000, 3600) == 86400
    assert clamp_job_timeout(1200, 3600) == 1200


def test_mock_cylinder_solve_records_timeout(tmp_path: Path) -> None:
    _setup(tmp_path)
    created = srv.create_case(name="cyl_demo", template="cylinder_aeroacoustic")
    assert created["success"] is True
    described = srv.describe_case(case_name="cyl_demo")
    assert described["success"] is True
    assert described["data"]["solver"] == "pimpleFoam"

    started = srv.start_solver(case_name="cyl_demo", timeout_sec=1200)
    assert started["success"] is True
    assert started["data"]["meta"]["timeout_sec"] == 1200
    assert started["data"]["meta"]["solver"] == "pimpleFoam"
    assert "1200" in started["summary"]

    job_id = started["job_id"]
    state = "running"
    for _ in range(50):
        status = srv.get_job_status(job_id=job_id)
        state = status["data"].get("state", "")
        if state in {"finished", "failed", "stopped"}:
            break
        time.sleep(0.05)
    assert state == "finished"


def test_default_timeout_stays_3600(tmp_path: Path) -> None:
    _setup(tmp_path)
    srv.create_case(name="cyl_default", template="cylinder_aeroacoustic")
    started = srv.start_solver(case_name="cyl_default")
    assert started["success"] is True
    assert started["data"]["meta"]["timeout_sec"] == 3600


def test_describe_runtime_stays_on_cpu_image(tmp_path: Path) -> None:
    _setup(tmp_path)
    described = srv.describe_openfoam_runtime()
    assert described["success"] is True
    assert described["data"]["runtime"] == "cpu"
    assert described["data"]["image"] == "opencfd/openfoam-default:2506"
    assert described["data"]["gpus"] is None
    assert "no CUDA" in described["summary"]


def test_describe_gpu_without_image_fails(tmp_path: Path) -> None:
    _setup(tmp_path, openfoam_runtime=OpenFOAMRuntime.GPU, openfoam_gpu_image=None)
    described = srv.describe_openfoam_runtime()
    assert described["success"] is False
    assert "VCFD_OPENFOAM_GPU_IMAGE" in described["summary"]
