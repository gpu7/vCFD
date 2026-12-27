"""compare_to_analytical reads real fields and fails when it cannot."""

import json
from pathlib import Path

from vcfd.analytics.poiseuille import PipeParams, axial_velocity, pressure_drop
from vcfd.config import OpenFOAMMode, Settings
from vcfd.mcp_server import server as srv

REPO = Path(__file__).resolve().parents[1]


def _setup(tmp_path: Path, *, mode: OpenFOAMMode = OpenFOAMMode.MOCK) -> Settings:
    settings = Settings(
        cases_root=tmp_path / "workspace",
        templates_root=REPO / "cases" / "templates",
        jobs_root=tmp_path / "jobs",
        openfoam_mode=mode,
        max_concurrent_jobs=4,
        default_job_timeout_sec=60,
    )
    settings.ensure_dirs()
    srv._init(settings)
    return settings


def _pipe_case(tmp_path: Path, name: str = "pipe_check") -> tuple[Path, PipeParams]:
    srv.create_case(name=name, template="hagen_poiseuille", classification="public_demo")
    srv.set_pipe_parameters(
        case_name=name,
        radius=0.05,
        length=1.0,
        bulk_velocity=0.1,
        viscosity=0.1,
        density=1000.0,
        n_axial=4,
        n_radial=3,
    )
    pipe = PipeParams(
        radius=0.05,
        length=1.0,
        viscosity=0.1,
        density=1000.0,
        bulk_velocity=0.1,
    )
    return tmp_path / "workspace" / name, pipe


def _write_poiseuille(case: Path, pipe: PipeParams, *, n_axial: int = 4, n_radial: int = 3) -> None:
    """ASCII U and kinematic p that match Hagen–Poiseuille at cell centers."""
    tdir = case / "10"
    tdir.mkdir(parents=True)
    n_cells = n_axial * n_radial
    u_lines = ["internalField   nonuniform List<vector>", str(n_cells), "("]
    for j in range(n_radial):
        radius = (j + 0.5) / n_radial * pipe.radius
        speed = axial_velocity(pipe, radius)
        for _i in range(n_axial):
            u_lines.append(f"({speed:.12g} 0 0)")
    u_lines.extend([")", ";"])
    (tdir / "U").write_text("\n".join(u_lines) + "\n", encoding="utf-8")

    kinematic = pressure_drop(pipe) / pipe.density
    p_lines = ["internalField   nonuniform List<scalar>", str(n_cells), "("]
    for _j in range(n_radial):
        for i in range(n_axial):
            value = kinematic * (1.0 - i / (n_axial - 1))
            p_lines.append(f"{value:.12g}")
    p_lines.extend([")", ";"])
    (tdir / "p").write_text("\n".join(p_lines) + "\n", encoding="utf-8")


def test_no_solved_time_fails(tmp_path: Path):
    _setup(tmp_path)
    _pipe_case(tmp_path)
    result = srv.compare_to_analytical(case_name="pipe_check")
    assert result["success"] is False
    assert "max_rel_error" not in result["data"]
    assert "fallback" not in result["summary"].lower()


def test_time_dir_without_fields_fails(tmp_path: Path):
    _setup(tmp_path)
    case, _pipe = _pipe_case(tmp_path)
    (case / "4").mkdir()
    result = srv.compare_to_analytical(case_name="pipe_check")
    assert result["success"] is False
    assert "Velocity field U is missing" in result["summary"]
    assert "max_rel_error" not in result["data"]


def test_corrupt_u_fails(tmp_path: Path):
    _setup(tmp_path)
    case, _pipe = _pipe_case(tmp_path)
    tdir = case / "10"
    tdir.mkdir()
    (tdir / "U").write_text("this is not an OpenFOAM field\n", encoding="utf-8")
    (tdir / "p").write_text("internalField   uniform 1;\n", encoding="utf-8")
    result = srv.compare_to_analytical(case_name="pipe_check")
    assert result["success"] is False
    assert "unreadable" in result["summary"]
    assert "max_rel_error" not in result["data"]
    assert result["warnings"] == []
    assert "fallback" not in result["summary"].lower()


def test_truncated_u_fails(tmp_path: Path):
    _setup(tmp_path)
    case, _pipe = _pipe_case(tmp_path)
    tdir = case / "10"
    tdir.mkdir()
    (tdir / "U").write_text(
        "internalField   nonuniform List<vector>\n"
        "12\n"
        "(\n"
        "(0.2 0 0)\n"
        "(0.1 0 0)\n"
        ")\n"
        ";\n",
        encoding="utf-8",
    )
    (tdir / "p").write_text("internalField   uniform 0;\n", encoding="utf-8")
    result = srv.compare_to_analytical(case_name="pipe_check")
    assert result["success"] is False
    assert "unreadable" in result["summary"]
    assert "max_rel_error" not in result["data"]


def test_missing_p_fails(tmp_path: Path):
    _setup(tmp_path)
    case, _pipe = _pipe_case(tmp_path)
    tdir = case / "10"
    tdir.mkdir()
    (tdir / "U").write_text("internalField   uniform (0.2 0 0);\n", encoding="utf-8")
    result = srv.compare_to_analytical(case_name="pipe_check")
    assert result["success"] is False
    assert "Pressure field p is missing" in result["summary"]


def test_corrupt_p_fails(tmp_path: Path):
    _setup(tmp_path)
    case, _pipe = _pipe_case(tmp_path)
    tdir = case / "10"
    tdir.mkdir()
    (tdir / "U").write_text("internalField   uniform (0.2 0 0);\n", encoding="utf-8")
    (tdir / "p").write_text("internalField   garbage;\n", encoding="utf-8")
    result = srv.compare_to_analytical(case_name="pipe_check")
    assert result["success"] is False
    assert "Pressure field p" in result["summary"]
    assert "unreadable" in result["summary"]
    stored = json.loads((case / "validation.json").read_text(encoding="utf-8"))
    assert stored == result
    assert stored["data"]["validation_path"].endswith("validation.json")


def test_synthetic_field_pressure_drop_is_small(tmp_path: Path):
    _setup(tmp_path, mode=OpenFOAMMode.DOCKER)
    case, pipe = _pipe_case(tmp_path)
    _write_poiseuille(case, pipe)
    result = srv.compare_to_analytical(case_name="pipe_check", brief=False)
    assert result["success"] is True
    assert result["data"]["validating"] is True
    assert result["data"]["max_rel_error"] < 1e-9
    assert result["data"]["delta_p_rel_error"] < 1e-9
    assert abs(result["data"]["delta_p_sampled_pa"] - pressure_drop(pipe)) < 1e-8
    assert result["data"]["rel_error_normalization"] == "centerline_velocity"
    assert "fallback" not in result["summary"].lower()


def test_synthetic_field_in_mock_mode_is_non_validating(tmp_path: Path):
    _setup(tmp_path, mode=OpenFOAMMode.MOCK)
    case, pipe = _pipe_case(tmp_path)
    _write_poiseuille(case, pipe)
    result = srv.compare_to_analytical(case_name="pipe_check", brief=False)
    assert result["success"] is True
    assert result["data"]["validating"] is False
    assert "non-validating" in result["summary"]
    stored = json.loads((case / "validation.json").read_text(encoding="utf-8"))
    assert stored == result
    assert stored["data"]["geometry"] == "axisymmetric_wedge_pipe"
    assert "delta_p_analytical_pa" in stored["data"]
    assert result["data"]["max_rel_error"] < 1e-9
    assert result["data"]["delta_p_rel_error"] < 1e-9
    assert abs(result["data"]["delta_p_sampled_pa"] - pressure_drop(pipe)) < 1e-8
