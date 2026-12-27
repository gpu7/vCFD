"""Gmsh STEP to MSH v2.2 meshing, gmshToFoam dispatch, and mesher overrides."""

from __future__ import annotations

from pathlib import Path

import pytest

from vcfd.cad.gmsh_discover import GmshNotFoundError, discover_gmsh_cmd, require_gmsh
from vcfd.cad.gmsh_mesh import find_case_step, generate_gmsh_mesh, write_mock_msh
from vcfd.config import OpenFOAMMode, Settings
from vcfd.mcp_server import server as srv
from vcfd.mcp_server.foam_runner import FoamRunner, RunResult
from vcfd.mcp_server.gmsh_boundary import mock_gmsh_boundary, set_walls_patch_type_wall
from vcfd.mcp_server.paths import resolve_case_dir
from vcfd.mcp_server.snappy import mesh_commands, resolve_mesher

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
        gmsh_cmd=None,
    )
    settings.ensure_dirs()
    srv._init(settings)
    return settings


def _write_step(case: Path, name: str | None = None) -> Path:
    cad = case / "cad"
    cad.mkdir(parents=True, exist_ok=True)
    path = cad / f"{name or case.name}.step"
    path.write_text(
        "ISO-10303-21;\nHEADER;\nENDSEC;\nDATA;\nENDSEC;\nEND-ISO-10303-21;\n",
        encoding="utf-8",
    )
    return path


def test_mock_msh_is_valid_v22(tmp_path: Path):
    path = tmp_path / "pipe.msh"
    write_mock_msh(path, geometry_name="pipe")
    text = path.read_text(encoding="utf-8")
    assert text.startswith("$MeshFormat\n2.2 0 8\n")
    assert "mock: true" in text
    assert '$PhysicalNames' in text
    assert '"inlet"' in text and '"outlet"' in text and '"walls"' in text
    assert '"fluid"' in text
    assert "$Elements" in text


def test_mock_generate_mesh_gmsh_pipeline(tmp_path: Path):
    _setup(tmp_path)
    assert srv.create_case(
        name="gmshpipe",
        template="pipe_cad_3d",
        classification="public_demo",
    )["success"]
    cad = srv.generate_cad_geometry(case_name="gmshpipe")
    assert cad["success"] is True

    meshed = srv.generate_mesh(case_name="gmshpipe", mesher="gmsh")
    assert meshed["success"] is True
    data = meshed["data"]
    assert data["mesher"] == "gmsh"
    assert data["mock"] is True
    assert data["step_path"].endswith("gmshpipe.step")
    assert data["msh_path"].endswith("gmshpipe.msh")
    assert data["commands_run"] == ["gmsh", "gmshToFoam cad/gmshpipe.msh"]
    assert data["patches_updated"] == ["walls"]
    assert "summary" in meshed and "job_id" in meshed and "warnings" in meshed
    assert any("placeholder" in w.lower() or "mock" in w.lower() for w in meshed["warnings"])

    case = tmp_path / "workspace" / "gmshpipe"
    msh = (case / "cad" / "gmshpipe.msh").read_text(encoding="utf-8")
    assert "2.2 0 8" in msh
    assert "mock: true" in msh
    boundary = (case / "constant" / "polyMesh" / "boundary").read_text(encoding="utf-8")
    assert "walls" in boundary
    assert "type            wall;" in boundary
    assert "type            patch;" in boundary


def test_gmsh_requires_step_file(tmp_path: Path):
    _setup(tmp_path)
    assert srv.create_case(
        name="nostep",
        template="pipe_cad_3d",
        classification="public_demo",
    )["success"]
    meshed = srv.generate_mesh(case_name="nostep", mesher="gmsh")
    assert meshed["success"] is False
    assert "generate_cad_geometry" in meshed["summary"]
    assert ".step" in meshed["summary"]


def test_path_jail_rejects_traversal(tmp_path: Path):
    _setup(tmp_path)
    with pytest.raises(ValueError):
        resolve_case_dir(tmp_path / "workspace", "../outside", must_exist=False)
    result = srv.generate_mesh(case_name="../outside", mesher="gmsh")
    assert result["success"] is False
    assert "Invalid case name" in result["summary"]


def test_find_case_step_rejects_escape(tmp_path: Path):
    case = tmp_path / "jailed"
    outside = tmp_path / "outside.step"
    outside.write_text("step", encoding="utf-8")
    cad = case / "cad"
    cad.mkdir(parents=True)
    sneaky = cad / "jailed.step"
    sneaky.symlink_to(outside)
    with pytest.raises(ValueError, match="escapes"):
        find_case_step(case)


def test_non_mock_missing_gmsh_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    _setup(tmp_path, mode=OpenFOAMMode.DOCKER)
    assert srv.create_case(
        name="needgmsh",
        template="hagen_poiseuille",
        classification="public_demo",
    )["success"]
    case = tmp_path / "workspace" / "needgmsh"
    _write_step(case)
    monkeypatch.setattr("vcfd.cad.gmsh_mesh.require_gmsh", _raise_missing)
    result = srv.generate_mesh(case_name="needgmsh", mesher="gmsh")
    assert result["success"] is False
    assert "Gmsh was not found" in result["summary"]


def _raise_missing(_explicit=None):
    raise GmshNotFoundError(
        "Gmsh was not found. Install the gmsh Python package or the gmsh "
        "executable, or set VCFD_GMSH_CMD to the gmsh executable. Mock mode "
        "(VCFD_OPENFOAM_MODE=mock) writes a placeholder MSH v2.2 file without Gmsh."
    )


def test_discover_prefers_env_path_and_homebrew(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    fake = tmp_path / "gmsh"
    fake.write_text("#!/bin/sh\n", encoding="utf-8")
    fake.chmod(0o755)
    monkeypatch.setenv("VCFD_GMSH_CMD", str(fake))
    assert discover_gmsh_cmd() == str(fake.resolve())

    monkeypatch.delenv("VCFD_GMSH_CMD", raising=False)
    monkeypatch.setattr(
        "vcfd.cad.gmsh_discover.shutil.which",
        lambda name: "/usr/bin/gmsh" if name == "gmsh" else None,
    )
    assert discover_gmsh_cmd() == "/usr/bin/gmsh"

    monkeypatch.setattr("vcfd.cad.gmsh_discover.shutil.which", lambda _name: None)
    monkeypatch.setattr(
        "vcfd.cad.gmsh_discover.Path.is_file",
        lambda self: str(self) == "/opt/homebrew/bin/gmsh",
    )
    monkeypatch.setattr("vcfd.cad.gmsh_discover.os.access", lambda *_args, **_kwargs: True)
    assert discover_gmsh_cmd() == "/opt/homebrew/bin/gmsh"

    monkeypatch.setattr("vcfd.cad.gmsh_discover.Path.is_file", lambda self: False)
    assert discover_gmsh_cmd() is None


def test_discover_missing_explicit_path(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("VCFD_GMSH_CMD", "/no/such/gmsh")
    monkeypatch.setattr("vcfd.cad.gmsh_discover.shutil.which", lambda _name: None)
    with pytest.raises(GmshNotFoundError, match="VCFD_GMSH_CMD"):
        discover_gmsh_cmd()


def test_require_gmsh_errors_when_absent(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("VCFD_GMSH_CMD", raising=False)
    monkeypatch.setattr("vcfd.cad.gmsh_discover.python_gmsh_available", lambda: False)
    monkeypatch.setattr("vcfd.cad.gmsh_discover.discover_gmsh_cmd", lambda _explicit=None: None)
    with pytest.raises(GmshNotFoundError, match="Gmsh was not found"):
        require_gmsh()


def _record_exec(monkeypatch: pytest.MonkeyPatch, case: Path) -> list[str]:
    shells: list[str] = []

    def fake_exec(self, cmd, *, timeout, mode):  # noqa: ARG001
        shells.append(cmd[-1])
        poly = case / "constant" / "polyMesh"
        poly.mkdir(parents=True, exist_ok=True)
        (poly / "boundary").write_text(mock_gmsh_boundary(), encoding="utf-8")
        (poly / "points").write_text("// mock points\n", encoding="utf-8")
        return RunResult(0, "Mesh OK.\nnCells: 1\n", cmd, mode)

    monkeypatch.setattr(FoamRunner, "_exec", fake_exec)
    monkeypatch.setattr(
        "vcfd.mcp_server.foam_runner.shutil.which",
        lambda _name: "/usr/bin/docker",
    )
    return shells


def test_docker_gmsh_runs_gmsh_to_foam(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    _setup(tmp_path, mode=OpenFOAMMode.MOCK)
    assert srv.create_case(
        name="dockgmsh",
        template="pipe_cad_3d",
        classification="public_demo",
    )["success"]
    case = tmp_path / "workspace" / "dockgmsh"
    _write_step(case)

    settings = _setup(tmp_path, mode=OpenFOAMMode.DOCKER)
    monkeypatch.setattr(
        "vcfd.cad.gmsh_mesh.require_gmsh",
        lambda _explicit=None: ("/usr/bin/gmsh", False),
    )

    def fake_cli(cmd, case_dir, step_path, msh_path, **_kwargs):
        assert cmd == "/usr/bin/gmsh"
        write_mock_msh(msh_path, geometry_name=case_dir.name)
        text = msh_path.read_text(encoding="utf-8").replace("mock: true", "generated: cli")
        msh_path.write_text(text, encoding="utf-8")

    monkeypatch.setattr("vcfd.cad.gmsh_mesh._mesh_with_cli", fake_cli)
    shells = _record_exec(monkeypatch, case)
    result = srv.generate_mesh(case_name="dockgmsh", mesher="gmsh", mesh_size_m=0.2)
    assert result["success"] is True
    assert result["data"]["mesher"] == "gmsh"
    assert result["data"]["mock"] is False
    assert any("gmshToFoam" in shell and "cad/dockgmsh.msh" in shell for shell in shells)
    boundary = (case / "constant" / "polyMesh" / "boundary").read_text(encoding="utf-8")
    assert "type            wall;" in boundary
    assert settings.openfoam_mode == OpenFOAMMode.DOCKER


def test_native_gmsh_runs_gmsh_to_foam(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    _setup(tmp_path, mode=OpenFOAMMode.MOCK)
    assert srv.create_case(
        name="natgmsh",
        template="pipe_cad_3d",
        classification="public_demo",
    )["success"]
    case = tmp_path / "workspace" / "natgmsh"
    _write_step(case)

    settings = Settings(
        cases_root=tmp_path / "workspace",
        templates_root=REPO / "cases" / "templates",
        jobs_root=tmp_path / "jobs",
        openfoam_mode=OpenFOAMMode.NATIVE,
        default_job_timeout_sec=60,
    )
    srv._init(settings)
    monkeypatch.setattr(
        "vcfd.cad.gmsh_mesh.require_gmsh",
        lambda _explicit=None: (None, True),
    )

    def fake_python(step_path, msh_path, **_kwargs):
        write_mock_msh(msh_path, geometry_name="natgmsh")
        text = msh_path.read_text(encoding="utf-8").replace("mock: true", "generated: python")
        msh_path.write_text(text, encoding="utf-8")
        return {"inlet": [1], "outlet": [2], "walls": [3]}

    monkeypatch.setattr("vcfd.cad.gmsh_mesh._mesh_with_python_api", fake_python)
    shells = _record_exec(monkeypatch, case)
    result = srv.generate_mesh(case_name="natgmsh", mesher="gmsh")
    assert result["success"] is True
    assert any("gmshToFoam" in shell and "cad/natgmsh.msh" in shell for shell in shells)
    assert result["data"]["patches_updated"] == ["walls"]


def test_walls_patch_type_rewrite(tmp_path: Path):
    boundary = tmp_path / "boundary"
    boundary.write_text(mock_gmsh_boundary(), encoding="utf-8")
    updated = set_walls_patch_type_wall(boundary)
    assert updated == ["walls"]
    text = boundary.read_text(encoding="utf-8")
    walls = text.split("walls", 1)[1]
    assert "type            wall;" in walls
    inlet = text.split("inlet", 1)[1].split("outlet", 1)[0]
    assert "type            patch;" in inlet


def test_auto_blockmesh_and_snappy_unchanged(tmp_path: Path):
    _setup(tmp_path)
    assert srv.create_case(
        name="wedge",
        template="hagen_poiseuille",
        classification="public_demo",
    )["success"]
    meshed = srv.generate_mesh(case_name="wedge")
    assert meshed["success"] is True
    assert meshed["data"]["snappy"] is False
    assert meshed["data"]["steps"] == ["blockMesh"]
    assert meshed["data"]["mesher"] == "blockMesh"
    case = tmp_path / "workspace" / "wedge"
    assert mesh_commands(case) == [["blockMesh"]]
    assert resolve_mesher(case) == "blockMesh"

    assert srv.create_case(
        name="cadkeep",
        template="pipe_cad_3d",
        classification="public_demo",
    )["success"]
    assert srv.generate_cad_geometry(case_name="cadkeep")["success"]
    snappy = srv.generate_mesh(case_name="cadkeep")
    assert snappy["success"] is True
    assert snappy["data"]["snappy"] is True
    assert snappy["data"]["mesher"] == "snappyHexMesh"
    assert snappy["data"]["steps"] == [
        "blockMesh",
        "surfaceFeatureExtract",
        "snappyHexMesh -overwrite",
    ]


def test_explicit_blockmesh_skips_snappy(tmp_path: Path):
    _setup(tmp_path)
    assert srv.create_case(
        name="forceblock",
        template="pipe_cad_3d",
        classification="public_demo",
    )["success"]
    meshed = srv.generate_mesh(case_name="forceblock", mesher="blockMesh")
    assert meshed["success"] is True
    assert meshed["data"]["steps"] == ["blockMesh"]
    assert meshed["data"]["snappy"] is False
    assert meshed["data"]["mesher"] == "blockMesh"


def test_unsupported_mesher_fails(tmp_path: Path):
    _setup(tmp_path)
    assert srv.create_case(
        name="badmesher",
        template="hagen_poiseuille",
        classification="public_demo",
    )["success"]
    result = srv.generate_mesh(case_name="badmesher", mesher="cfMesh")
    assert result["success"] is False
    assert "Unsupported mesher" in result["summary"]


def test_generate_gmsh_mesh_stays_inside_case(tmp_path: Path):
    settings = _setup(tmp_path)
    assert srv.create_case(
        name="jailedmsh",
        template="hagen_poiseuille",
        classification="public_demo",
    )["success"]
    case = resolve_case_dir(settings.cases_root, "jailedmsh", must_exist=True)
    _write_step(case)
    meta = generate_gmsh_mesh(case, settings)
    for key in ("step_path", "msh_path", "metadata_path"):
        resolved = Path(meta[key]).resolve()
        assert str(resolved).startswith(str(case.resolve()) + "/")
    assert meta["mock"] is True
