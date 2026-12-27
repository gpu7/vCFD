"""CAD geometry generation: validation, mock STLs, FreeCAD discovery, MCP shape."""

from __future__ import annotations

import json
import math
import os
from pathlib import Path

import pytest

from vcfd.cad.discover import FreeCADNotFoundError, discover_freecad_cmd, require_freecad_cmd
from vcfd.cad.generate import generate_cad_geometry as write_cad
from vcfd.cad.params import validate_cad_params
from vcfd.cad.stl import read_ascii_stl_vertices
from vcfd.config import OpenFOAMMode, Settings
from vcfd.mcp_server import server as srv
from vcfd.mcp_server.paths import resolve_case_dir

REPO = Path(__file__).resolve().parents[1]


def _setup(tmp_path: Path, *, mode: OpenFOAMMode = OpenFOAMMode.MOCK) -> Settings:
    settings = Settings(
        cases_root=tmp_path / "workspace",
        templates_root=REPO / "cases" / "templates",
        jobs_root=tmp_path / "jobs",
        openfoam_mode=mode,
        max_concurrent_jobs=4,
        default_job_timeout_sec=60,
        auto_open_paraview=False,
        freecad_cmd=None,
    )
    settings.ensure_dirs()
    srv._init(settings)
    return settings


def _stl_header_ok(path: Path, patch: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert text.startswith(f"solid {patch}\n")
    assert text.rstrip().endswith(f"endsolid {patch}")
    assert "facet normal" in text
    assert "vertex" in text


def test_validate_cad_params_defaults_and_rejects():
    ok = validate_cad_params(
        shape="pipe",
        radius_m=0.5,
        length_m=10.0,
        geometry_name="pipe3d",
        linear_deflection_mm=1.0,
        angular_deflection_deg=15.0,
    )
    assert ok["shape"] == "pipe"
    with pytest.raises(ValueError, match="radius_m"):
        validate_cad_params(
            shape="pipe",
            radius_m=0.0,
            length_m=10.0,
            geometry_name="pipe3d",
            linear_deflection_mm=1.0,
            angular_deflection_deg=15.0,
        )
    with pytest.raises(ValueError, match="length_m"):
        validate_cad_params(
            shape="pipe",
            radius_m=0.5,
            length_m=-1.0,
            geometry_name="pipe3d",
            linear_deflection_mm=1.0,
            angular_deflection_deg=15.0,
        )
    with pytest.raises(ValueError, match="Unsupported shape"):
        validate_cad_params(
            shape="elbow",
            radius_m=0.5,
            length_m=10.0,
            geometry_name="pipe3d",
            linear_deflection_mm=1.0,
            angular_deflection_deg=15.0,
        )
    with pytest.raises(ValueError, match="geometry name"):
        validate_cad_params(
            shape="pipe",
            radius_m=0.5,
            length_m=10.0,
            geometry_name="../escape",
            linear_deflection_mm=1.0,
            angular_deflection_deg=15.0,
        )


def test_path_jail_rejects_traversal(tmp_path: Path):
    _setup(tmp_path)
    with pytest.raises(ValueError):
        resolve_case_dir(tmp_path / "workspace", "../outside", must_exist=False)
    result = srv.generate_cad_geometry(case_name="../outside")
    assert result["success"] is False
    assert "Invalid case name" in result["summary"]


def test_generate_cad_requires_existing_case(tmp_path: Path):
    _setup(tmp_path)
    result = srv.generate_cad_geometry(case_name="missing_pipe")
    assert result["success"] is False
    assert "not found" in result["summary"].lower()


def test_mock_mode_writes_meter_scaled_named_stls(tmp_path: Path):
    _setup(tmp_path)
    created = srv.create_case(
        name="pipe3d",
        template="hagen_poiseuille",
        classification="public_demo",
    )
    assert created["success"] is True

    result = srv.generate_cad_geometry(case_name="pipe3d")
    assert result["success"] is True
    assert result["data"]["mock"] is True
    assert result["data"]["shape"] == "pipe"
    assert result["data"]["radius_m"] == 0.5
    assert result["data"]["length_m"] == 10.0
    assert result["data"]["patches"] == ["inlet", "outlet", "walls"]
    assert "summary" in result and "success" in result
    assert "job_id" in result and "warnings" in result
    assert any("placeholder" in w.lower() or "mock" in w.lower() for w in result["warnings"])

    case = tmp_path / "workspace" / "pipe3d"
    for patch in ("inlet", "outlet", "walls"):
        stl = case / "constant" / "triSurface" / f"{patch}.stl"
        assert stl.is_file()
        _stl_header_ok(stl, patch)
        assert result["data"]["triangle_counts"][patch] > 0

    assert (case / "cad" / "pipe3d.FCStd").is_file()
    assert (case / "cad" / "pipe3d.step").is_file()
    assert "mock" in (case / "cad" / "pipe3d.FCStd").read_text(encoding="utf-8").lower()

    bbox = result["data"]["bounding_box_m"]
    assert bbox["xmin"] == pytest.approx(0.0)
    assert bbox["xmax"] == pytest.approx(10.0)
    assert bbox["ymin"] == pytest.approx(-0.5)
    assert bbox["ymax"] == pytest.approx(0.5)
    assert bbox["zmin"] == pytest.approx(-0.5)
    assert bbox["zmax"] == pytest.approx(0.5)
    assert result["data"]["volume_m3"] == pytest.approx(math.pi * 0.5 * 0.5 * 10.0)

    wall_pts = read_ascii_stl_vertices(case / "constant" / "triSurface" / "walls.stl")
    radii = [math.hypot(y, z) for _, y, z in wall_pts]
    assert max(radii) == pytest.approx(0.5, rel=1e-6)
    xs = [x for x, _, _ in wall_pts]
    assert min(xs) == pytest.approx(0.0)
    assert max(xs) == pytest.approx(10.0)
    # Coordinates are metres, not FreeCAD millimetres.
    assert max(abs(v) for pt in wall_pts for v in pt) < 20.0


def test_mock_custom_size_and_geometry_name(tmp_path: Path):
    _setup(tmp_path)
    assert srv.create_case(
        name="shortpipe",
        template="hagen_poiseuille",
        classification="public_demo",
    )["success"]
    result = srv.generate_cad_geometry(
        case_name="shortpipe",
        radius_m=0.05,
        length_m=1.0,
        geometry_name="fluid",
    )
    assert result["success"] is True
    case = tmp_path / "workspace" / "shortpipe"
    assert (case / "cad" / "fluid.FCStd").is_file()
    bbox = result["data"]["bounding_box_m"]
    assert bbox["xmax"] == pytest.approx(1.0)
    assert bbox["ymax"] == pytest.approx(0.05)


def test_mcp_rejects_invalid_parameters(tmp_path: Path):
    _setup(tmp_path)
    assert srv.create_case(
        name="badparams",
        template="hagen_poiseuille",
        classification="public_demo",
    )["success"]
    bad_r = srv.generate_cad_geometry(case_name="badparams", radius_m=0.0)
    assert bad_r["success"] is False
    assert "radius_m" in bad_r["summary"]
    bad_shape = srv.generate_cad_geometry(case_name="badparams", shape="diffuser")
    assert bad_shape["success"] is False
    assert "Unsupported shape" in bad_shape["summary"]


def test_discover_prefers_env_and_path(tmp_path: Path, monkeypatch):
    fake = tmp_path / "FreeCADCmd"
    fake.write_text("#!/bin/sh\n", encoding="utf-8")
    fake.chmod(0o755)
    monkeypatch.setenv("VCFD_FREECAD_CMD", str(fake))
    assert discover_freecad_cmd() == str(fake.resolve())

    monkeypatch.delenv("VCFD_FREECAD_CMD", raising=False)
    monkeypatch.setattr(
        "vcfd.cad.discover.shutil.which",
        lambda name: "/opt/freecad/FreeCADCmd" if name == "FreeCADCmd" else None,
    )
    assert discover_freecad_cmd() == "/opt/freecad/FreeCADCmd"

    monkeypatch.setattr("vcfd.cad.discover.shutil.which", lambda _name: None)
    monkeypatch.setattr("vcfd.cad.discover.Path.is_file", lambda self: False)
    assert discover_freecad_cmd() is None
    with pytest.raises(FreeCADNotFoundError, match="FreeCADCmd was not found"):
        require_freecad_cmd()


def test_discover_missing_explicit_path(monkeypatch):
    monkeypatch.setenv("VCFD_FREECAD_CMD", "/no/such/FreeCADCmd")
    monkeypatch.setattr("vcfd.cad.discover.shutil.which", lambda _name: None)
    with pytest.raises(FreeCADNotFoundError, match="VCFD_FREECAD_CMD"):
        discover_freecad_cmd()


def test_non_mock_missing_freecad_fails(tmp_path: Path, monkeypatch):
    settings = _setup(tmp_path, mode=OpenFOAMMode.DOCKER)
    assert srv.create_case(
        name="needfc",
        template="hagen_poiseuille",
        classification="public_demo",
    )["success"]
    monkeypatch.setattr("vcfd.cad.generate.require_freecad_cmd", _raise_missing)
    result = srv.generate_cad_geometry(case_name="needfc")
    assert result["success"] is False
    assert "FreeCADCmd was not found" in result["summary"]
    assert settings.openfoam_mode == OpenFOAMMode.DOCKER


def _raise_missing(_explicit=None):
    raise FreeCADNotFoundError(
        "FreeCADCmd was not found. Install FreeCAD or set VCFD_FREECAD_CMD "
        "to the FreeCADCmd executable. Mock mode (VCFD_OPENFOAM_MODE=mock) "
        "writes placeholder CAD and STL files without FreeCAD."
    )


def test_freecad_invocation_uses_discovered_cmd(tmp_path: Path, monkeypatch):
    settings = _setup(tmp_path, mode=OpenFOAMMode.NATIVE)
    settings.freecad_cmd = "/opt/FreeCADCmd"
    srv._init(settings)
    assert srv.create_case(
        name="realcad",
        template="hagen_poiseuille",
        classification="public_demo",
    )["success"]
    case = tmp_path / "workspace" / "realcad"
    seen: dict[str, object] = {}

    def fake_require(explicit=None):
        seen["explicit"] = explicit
        return explicit or "/opt/FreeCADCmd"

    def fake_run(cmd, **kwargs):
        seen["cmd"] = list(cmd)
        seen["env"] = kwargs.get("env")
        seen["cwd"] = kwargs.get("cwd")
        cad = case / "cad"
        tri = case / "constant" / "triSurface"
        cad.mkdir(parents=True, exist_ok=True)
        tri.mkdir(parents=True, exist_ok=True)
        (cad / "realcad.FCStd").write_text("fcstd", encoding="utf-8")
        (cad / "realcad.step").write_text("step", encoding="utf-8")
        for patch in ("inlet", "outlet", "walls"):
            (tri / f"{patch}.stl").write_text(
                f"solid {patch}\nendsolid {patch}\n", encoding="utf-8"
            )
        meta = {
            "shape": "pipe",
            "geometry_name": "realcad",
            "radius_m": 0.5,
            "length_m": 10.0,
            "mock": False,
            "fcstd_path": str(cad / "realcad.FCStd"),
            "step_path": str(cad / "realcad.step"),
            "stl_paths": {p: str(tri / f"{p}.stl") for p in ("inlet", "outlet", "walls")},
            "patches": ["inlet", "outlet", "walls"],
            "triangle_counts": {"inlet": 1, "outlet": 1, "walls": 1},
            "bounding_box_m": {
                "xmin": 0.0,
                "xmax": 10.0,
                "ymin": -0.5,
                "ymax": 0.5,
                "zmin": -0.5,
                "zmax": 0.5,
            },
            "volume_m3": math.pi * 2.5,
        }
        (cad / "realcad.json").write_text(json.dumps(meta), encoding="utf-8")

        class _Proc:
            returncode = 0
            stdout = "VCFD_CAD_JSON:{}"
            stderr = ""

        return _Proc()

    monkeypatch.setattr("vcfd.cad.generate.require_freecad_cmd", fake_require)
    monkeypatch.setattr("vcfd.cad.generate.subprocess.run", fake_run)

    result = srv.generate_cad_geometry(case_name="realcad")
    assert result["success"] is True
    assert result["data"]["mock"] is False
    assert seen["explicit"] == "/opt/FreeCADCmd"
    cmd = seen["cmd"]
    assert isinstance(cmd, list)
    assert cmd[0] == "/opt/FreeCADCmd"
    assert cmd[1].endswith("freecad_generate.py")
    env = seen["env"]
    assert isinstance(env, dict)
    assert Path(env["VCFD_CAD_PARAMS"]).is_file()
    params = json.loads(Path(env["VCFD_CAD_PARAMS"]).read_text(encoding="utf-8"))
    assert params["radius_m"] == 0.5
    assert params["length_m"] == 10.0
    assert params["shape"] == "pipe"
    assert seen["cwd"] == str(case.resolve())


def test_write_cad_stays_inside_case(tmp_path: Path):
    settings = _setup(tmp_path)
    assert srv.create_case(
        name="jailed",
        template="hagen_poiseuille",
        classification="public_demo",
    )["success"]
    case = resolve_case_dir(settings.cases_root, "jailed", must_exist=True)
    meta = write_cad(case, settings, radius_m=0.2, length_m=2.0)
    for path in [meta["fcstd_path"], meta["step_path"], *meta["stl_paths"].values()]:
        resolved = Path(path).resolve()
        assert str(resolved).startswith(str(case.resolve()) + os.sep)
