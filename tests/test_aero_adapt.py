"""Parameter overrides for the aeroacoustic templates."""

from __future__ import annotations

import re
import time
from pathlib import Path

from vcfd.aero.adapt import adapt_case, load_override_file, resolve_aero_params, validate_setup
from vcfd.aero.blockmesh import write_side_mirror_blockmesh, write_tandem_blockmesh
from vcfd.config import OpenFOAMMode, Settings
from vcfd.mcp_server import server as srv

REPO = Path(__file__).resolve().parents[1]
TEMPLATES = REPO / "cases" / "templates"


def _setup(tmp_path: Path) -> None:
    settings = Settings(
        cases_root=tmp_path / "workspace",
        templates_root=TEMPLATES,
        jobs_root=tmp_path / "jobs",
        openfoam_mode=OpenFOAMMode.MOCK,
        max_concurrent_jobs=4,
        default_job_timeout_sec=60,
    )
    settings.ensure_dirs()
    srv._init(settings)


def _vertices(text: str) -> list[tuple[float, float, float]]:
    found = re.findall(r"^\s+\(([-+0-9.eE]+) ([-+0-9.eE]+) ([-+0-9.eE]+)\)", text, re.M)
    return [(float(x), float(y), float(z)) for x, y, z in found]


def _nu(text: str) -> float:
    match = re.search(r"nu\s+\[[^\]]+\]\s+([-+0-9.eE]+)", text)
    assert match is not None
    return float(match.group(1))


def test_example_configs_resolve() -> None:
    tandem = load_override_file(REPO / "cases" / "adapt" / "tandem_30ms.json")
    template = tandem.pop("template")
    params = resolve_aero_params(template, tandem)
    assert params["freestream_velocity"] == 30
    assert params["observer_distance_diameters"] == 20
    assert params["reynolds_number"] == 150
    mirror = load_override_file(REPO / "cases" / "adapt" / "side_mirror_fine.json")
    params = resolve_aero_params(mirror.pop("template"), mirror)
    assert params["mesh_density"] == "fine"


def test_reference_meshes_keep_cell_counts() -> None:
    tandem = write_tandem_blockmesh(0.1, 0.4, fine=False)
    mirror = write_side_mirror_blockmesh(0.1, fine=False)
    assert "1248 cells" in tandem
    assert "568 cells" in mirror


def test_tandem_30ms_holds_reynolds_and_places_observers(tmp_path: Path) -> None:
    params = resolve_aero_params(
        "tandem_cylinders",
        {"freestream_velocity": 30, "observer_distance_diameters": 20},
    )
    assert params["reynolds_number"] == 150
    assert abs(params["kinematic_viscosity"] - 0.02) < 1e-12
    path, written, warnings = adapt_case(
        tmp_path / "cases",
        TEMPLATES,
        "tandem30",
        "tandem_cylinders",
        {"freestream_velocity": 30, "observer_distance_diameters": 20},
    )
    assert warnings == []
    assert written["freestream_velocity"] == 30
    velocity = (path / "0" / "U").read_text(encoding="utf-8")
    assert "uniform (30 0 0)" in velocity
    nu = _nu((path / "constant" / "transportProperties").read_text(encoding="utf-8"))
    assert abs(nu - 0.02) < 1e-12
    control = (path / "system" / "controlDict").read_text(encoding="utf-8")
    for point in ((0.2, 2.0), (0.2, -2.0), (2.2, 0.0), (-1.8, 0.0)):
        assert f"({point[0]:.8g} {point[1]:.8g} 0.005)" in control
    report = validate_setup(path)
    assert report["ok"] is True
    assert report["meshed"] is False


def test_observer_inside_the_mesh_fails_validation(tmp_path: Path) -> None:
    path, _params, _warnings = adapt_case(
        tmp_path / "cases",
        TEMPLATES,
        "too_close",
        "tandem_cylinders",
        {"observer_distance_diameters": 2},
    )
    report = validate_setup(path)
    assert report["ok"] is False
    assert any("inside the mesh" in item for item in report["errors"])


def test_cylinder_diameter_scales_the_outer_radius(tmp_path: Path) -> None:
    path, _params, _warnings = adapt_case(
        tmp_path / "cases",
        TEMPLATES,
        "wide",
        "cylinder_aeroacoustic",
        {"diameter": 0.2},
    )
    vertices = _vertices((path / "system" / "blockMeshDict").read_text(encoding="utf-8"))
    assert any(abs(x - 1.5) < 1e-6 and abs(y) < 1e-6 for x, y, _z in vertices)
    assert any(abs(x + 1.5) < 1e-6 and abs(y) < 1e-6 for x, y, _z in vertices)


def test_tandem_spacing_moves_the_downstream_cylinder(tmp_path: Path) -> None:
    path, params, _warnings = adapt_case(
        tmp_path / "cases",
        TEMPLATES,
        "spaced",
        "tandem_cylinders",
        {"spacing_over_diameter": 6},
    )
    assert abs(params["spacing"] - 0.6) < 1e-12
    vertices = _vertices((path / "system" / "blockMeshDict").read_text(encoding="utf-8"))
    assert any(abs(x - 0.65) < 1e-6 and abs(y) < 1e-6 for x, y, _z in vertices)


def test_fine_density_increases_cylinder_counts(tmp_path: Path) -> None:
    path, _params, _warnings = adapt_case(
        tmp_path / "cases",
        TEMPLATES,
        "finecyl",
        "cylinder_aeroacoustic",
        {"mesh_density": "fine"},
    )
    text = (path / "system" / "blockMeshDict").read_text(encoding="utf-8")
    assert "(32 16 1)" in text
    assert "(16 8 1)" not in text


def test_spacing_is_rejected_for_the_side_mirror() -> None:
    try:
        resolve_aero_params("side_mirror", {"spacing": 0.4})
    except ValueError as exc:
        assert "tandem" in str(exc)
    else:
        raise AssertionError("spacing should be rejected")


def test_mcp_adapt_validate_and_stock_solver(tmp_path: Path) -> None:
    _setup(tmp_path)
    created = srv.create_adapted_case(
        name="tandem30",
        template="tandem_cylinders",
        freestream_velocity=30,
        observer_distance_diameters=20, classification="public_demo")
    assert created["success"] is True
    assert "30" in created["summary"]
    assert "150" in created["summary"]
    checked = srv.validate_setup(case_name="tandem30")
    assert checked["success"] is True

    srv.create_case(
        name="cyl_stock",
        template="cylinder_aeroacoustic",
        classification="public_demo",
    )
    srv.generate_mesh(case_name="cyl_stock", background=False)
    started = srv.start_solver(case_name="cyl_stock")
    assert started["success"] is True
    assert started["job_id"]
    state = "queued"
    for _ in range(50):
        status = srv.get_job_status(job_id=started["job_id"])
        state = status["data"].get("state")
        if state in {"finished", "failed", "stopped"}:
            break
        time.sleep(0.05)
    assert state == "finished"


def test_high_reynolds_number_warns(tmp_path: Path) -> None:
    _path, _params, warnings = adapt_case(
        tmp_path / "cases",
        TEMPLATES,
        "fast",
        "cylinder_aeroacoustic",
        {"reynolds_number": 1000},
    )
    assert warnings
    assert "1000" in warnings[0]
