"""Cylinder Curle reference case and solver timeout clamp. Mock OpenFOAM only."""

import math
import re
import time
import zipfile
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


def _paren_triples(section: str) -> list[tuple[float, float, float]]:
    return [
        (float(x), float(y), float(z))
        for x, y, z in re.findall(
            r"\(([-\d.eE+]+) ([-\d.eE+]+) ([-\d.eE+]+)\)",
            section,
        )
    ]


def test_cylinder_reference_is_circular(tmp_path: Path) -> None:
    cases_root = tmp_path / "workspace"
    cases_root.mkdir()
    case = create_case_from_template(
        cases_root, TEMPLATES, "cyl1", "cylinder_aeroacoustic"
    )
    control = (case / "system" / "controlDict").read_text(encoding="utf-8")
    assert "pimpleFoam" in control
    assert "type            Curle" in control
    assert "fieldFunctionObjects" in control
    assert "endTime         0.2" in control
    assert "(0 5 0.005)" in control
    assert "(0 -5 0.005)" in control
    assert "(5 0 0.005)" in control
    assert "(-5 0 0.005)" in control
    meta = (case / "vcfd.json").read_text(encoding="utf-8")
    assert "pimpleFoam" in meta
    assert "circular_cylinder_2d" in meta
    assert "square_obstacle_stand_in" not in meta
    nu = (case / "constant" / "transportProperties").read_text(encoding="utf-8")
    assert "6.66667e-4" in nu
    mesh = (case / "system" / "blockMeshDict").read_text(encoding="utf-8")
    assert "walls" not in mesh
    vertices = _paren_triples(mesh.split("vertices", 1)[1].split(");", 1)[0])
    assert len(vertices) == 32
    radii = [math.hypot(x, y) for x, y, _z in vertices]
    assert all(abs(r - 0.05) < 1e-6 for r in radii[:16])
    assert all(abs(r - 0.75) < 1e-6 for r in radii[16:])
    arcs = _paren_triples(mesh.split("edges", 1)[1].split(");", 1)[0])
    assert len(arcs) == 32
    arc_radii = [math.hypot(x, y) for x, y, _z in arcs]
    assert sum(abs(r - 0.05) < 1e-5 for r in arc_radii) == 16
    assert sum(abs(r - 0.75) < 1e-5 for r in arc_radii) == 16


def test_clamp_job_timeout() -> None:
    assert clamp_job_timeout(None, 3600) == 3600
    assert clamp_job_timeout(30, 3600) == 60
    assert clamp_job_timeout(90000, 3600) == 86400
    assert clamp_job_timeout(1200, 3600) == 1200


def test_mock_cylinder_solve_records_timeout(tmp_path: Path) -> None:
    _setup(tmp_path)
    created = srv.create_case(
        name="cyl_demo",
        template="cylinder_aeroacoustic",
        classification="public_demo",
    )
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
    srv.create_case(
        name="cyl_default",
        template="cylinder_aeroacoustic",
        classification="public_demo",
    )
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


def test_create_case_states_cylinder_sequence(tmp_path: Path) -> None:
    _setup(tmp_path)
    created = srv.create_case(
        name="cyl_next",
        template="cylinder_aeroacoustic",
        classification="public_demo",
    )
    assert created["success"] is True
    assert "generate_mesh" in created["summary"]
    assert "0.2" in created["summary"]
    assert "3600" in created["summary"]


def test_voice_ami_boot_does_not_touch_token() -> None:
    text = (REPO / "deploy" / "aws" / "voice-ami-boot.sh").read_text(encoding="utf-8")
    assert "VCFD_AUTH_TOKEN" not in text
    assert "vcfd.env" not in text
    assert re.search(r">\s*/etc/vcfd/vcfd\.env", text) is None


def test_describe_gpu_without_image_fails(tmp_path: Path) -> None:
    _setup(tmp_path, openfoam_runtime=OpenFOAMRuntime.GPU, openfoam_gpu_image=None)
    described = srv.describe_openfoam_runtime()
    assert described["success"] is False
    assert "VCFD_OPENFOAM_GPU_IMAGE" in described["summary"]


def _write_observer(case: Path, name: str, body: str) -> None:
    dest = case / "postProcessing" / "curleObservers" / "0" / name
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(body, encoding="utf-8")
    (case / "0.2").mkdir(exist_ok=True)


def test_summarize_reads_curle_observers(tmp_path: Path) -> None:
    _setup(tmp_path)
    srv.create_case(name="cyl_sum", template="cylinder_aeroacoustic", classification="public_demo")
    early = srv.summarize_results(case_name="cyl_sum")
    assert early["success"] is True
    assert "not in postProcessing yet" in early["summary"]

    case = tmp_path / "workspace" / "cyl_sum"
    _write_observer(
        case,
        "observer0.dat",
        (
            "# Observer    : 0\n"
            "# Position    : (0.000000e+00 5.000000e+00 5.000000e-03)\n"
            "# Time        p(Curle)\n"
            "0.005         -3.922036e-08\n"
            "0.2           -2.5e-7\n"
        ),
    )
    _write_observer(
        case,
        "observer1",
        "# Position (5 0 0.005)\n0.2 3.0e-7\n",
    )
    summary = srv.summarize_results(case_name="cyl_sum", brief=False)
    assert summary["success"] is True
    assert "Curle observers: 2" in summary["summary"]
    assert summary["data"]["curle"][0]["position"] == [0.0, 5.0, 0.005]
    assert summary["data"]["curle"][0]["p_curle"] == -2.5e-7
    assert summary["data"]["curle"][1]["p_curle"] == 3.0e-7
    assert "pressure drop" not in summary["summary"]
    brief = srv.summarize_results(case_name="cyl_sum")
    assert "curle" not in brief["data"]
    assert brief["data"]["n_curle"] == 2
    assert brief["data"]["p_curle_min"] == -2.5e-7
    assert brief["data"]["p_curle_max"] == 3.0e-7


def test_compare_points_cylinder_at_summarize(tmp_path: Path) -> None:
    _setup(tmp_path)
    srv.create_case(name="cyl_cmp", template="cylinder_aeroacoustic", classification="public_demo")
    (tmp_path / "workspace" / "cyl_cmp" / "0.2").mkdir()
    compared = srv.compare_to_analytical(case_name="cyl_cmp")
    assert compared["success"] is False
    assert "summarize_results" in compared["summary"]


def test_export_zip_includes_curle_files(tmp_path: Path) -> None:
    _setup(tmp_path)
    srv.create_case(name="cyl_zip", template="cylinder_aeroacoustic", classification="public_demo")
    case = tmp_path / "workspace" / "cyl_zip"
    _write_observer(case, "observer0", "# Position (0 5 0.005)\n0.2 1.0e-8\n")
    exported = srv.export_for_paraview(case_name="cyl_zip", upload_s3=False)
    assert exported["success"] is True
    assert exported["data"]["curle_files"] == 1
    assert "Packed 1 Curle observer" in exported["summary"]
    with zipfile.ZipFile(exported["data"]["zip_path"]) as zf:
        names = zf.namelist()
    assert any(name.endswith("postProcessing/curleObservers/0/observer0") for name in names)


def test_demo_observer_sample_summarizes(tmp_path: Path) -> None:
    _setup(tmp_path)
    srv.create_case(name="tandem_demo", template="tandem_cylinders", classification="public_demo")
    case = tmp_path / "workspace" / "tandem_demo"
    sample = REPO / "docs" / "demos" / "tandem-adapted" / "example-observer.dat"
    dest = case / "postProcessing" / "curleObservers" / "0" / "observer0.dat"
    dest.parent.mkdir(parents=True)
    dest.write_text(sample.read_text(encoding="utf-8"), encoding="utf-8")
    (case / "0.2").mkdir()
    summary = srv.summarize_results(case_name="tandem_demo", brief=False)
    assert summary["success"] is True
    assert "Curle observers: 1" in summary["summary"]
    assert "pressure drop" not in summary["summary"]
    assert summary["data"]["curle"][0]["position"] == [0.2, 2.0, 0.005]
    assert summary["data"]["curle"][0]["p_curle"] == -4.5e-7
    readme = (REPO / "docs" / "demos" / "tandem-adapted" / "README.md").read_text(
        encoding="utf-8"
    )
    assert "tandem_30ms.json" in readme
    assert "summarize_results" in readme
    assert "export_for_paraview" in readme
