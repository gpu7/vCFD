"""snappyHexMesh dispatch, CAD pipe template, and blockMesh-only cases."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from vcfd.config import OpenFOAMMode, Settings
from vcfd.mcp_server import server as srv
from vcfd.mcp_server.foam_runner import FoamRunner, RunResult
from vcfd.mcp_server.snappy import (
    fit_pipe_cad_background,
    mesh_commands,
    require_snappy_surfaces,
)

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


def _write_stub_stl(path: Path, name: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"solid {name}\n"
        "  facet normal 0 0 1\n"
        "    outer loop\n"
        "      vertex 0 0 0\n"
        "      vertex 1 0 0\n"
        "      vertex 0 1 0\n"
        "    endloop\n"
        "  endfacet\n"
        f"endsolid {name}\n",
        encoding="utf-8",
    )


def test_pipe_cad_template_is_listed(tmp_path: Path):
    _setup(tmp_path)
    listed = srv.list_templates()
    assert listed["success"] is True
    assert "pipe_cad_3d" in listed["data"]["templates"]
    created = srv.create_case(name="cadpipe", template="pipe_cad_3d", classification="public_demo")
    assert created["success"] is True
    assert "generate_cad_geometry" in created["summary"]
    case = tmp_path / "workspace" / "cadpipe"
    assert (case / "system" / "snappyHexMeshDict").is_file()
    assert (case / "system" / "surfaceFeatureExtractDict").is_file()
    block = (case / "system" / "blockMeshDict").read_text(encoding="utf-8")
    assert "(-0.2 -0.6 -0.6)" in block
    assert "(10.2 0.6 0.6)" in block
    snap = (case / "system" / "snappyHexMeshDict").read_text(encoding="utf-8")
    assert "locationInMesh (5 0 0)" in snap
    assert "addLayers       false" in snap
    features = (case / "system" / "surfaceFeatureExtractDict").read_text(encoding="utf-8")
    assert "includedAngle   150" in features
    u = (case / "0" / "U").read_text(encoding="utf-8")
    assert "uniform (1 0 0)" in u


def test_cad_pipe_mock_pipeline(tmp_path: Path):
    _setup(tmp_path)
    assert srv.create_case(
        name="cadloop",
        template="pipe_cad_3d",
        classification="public_demo",
    )["success"]
    cad = srv.generate_cad_geometry(case_name="cadloop")
    assert cad["success"] is True
    assert cad["data"]["mesh_fit"]["location_in_mesh"] == [5.0, 0.0, 0.0]

    meshed = srv.generate_mesh(case_name="cadloop")
    assert meshed["success"] is True
    assert meshed["data"]["snappy"] is True
    assert meshed["data"]["steps"] == [
        "blockMesh",
        "surfaceFeatureExtract",
        "snappyHexMesh -overwrite",
    ]
    assert "snappyHexMesh" in meshed["summary"]
    case = tmp_path / "workspace" / "cadloop"
    assert (case / "constant" / "polyMesh" / "points").is_file()
    assert (case / "constant" / "triSurface" / "walls.eMesh").is_file()

    checked = srv.check_mesh(case_name="cadloop")
    assert checked["success"] is True

    started = srv.start_solver(case_name="cadloop")
    assert started["success"] is True
    assert _wait(started["job_id"])["data"]["state"] == "finished"

    exported = srv.export_for_paraview(case_name="cadloop")
    assert exported["success"] is True


def test_generate_mesh_requires_stls_when_snappy_dict_present(tmp_path: Path):
    _setup(tmp_path)
    assert srv.create_case(
        name="nostl",
        template="pipe_cad_3d",
        classification="public_demo",
    )["success"]
    meshed = srv.generate_mesh(case_name="nostl")
    assert meshed["success"] is False
    assert "generate_cad_geometry" in meshed["summary"]
    assert "snappyHexMeshDict" in meshed["summary"]
    assert not (tmp_path / "workspace" / "nostl" / "constant" / "polyMesh" / "points").is_file()


def test_blockmesh_only_cases_stay_on_blockmesh(tmp_path: Path):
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
    assert "snappyHexMesh" not in meshed["summary"]
    case = tmp_path / "workspace" / "wedge"
    assert mesh_commands(case) == [["blockMesh"]]


def test_resized_pipe_updates_background_box(tmp_path: Path):
    _setup(tmp_path)
    assert srv.create_case(
        name="shortcad",
        template="pipe_cad_3d",
        classification="public_demo",
    )["success"]
    cad = srv.generate_cad_geometry(case_name="shortcad", radius_m=0.25, length_m=2.0)
    assert cad["success"] is True
    fit = cad["data"]["mesh_fit"]
    assert fit["location_in_mesh"] == [1.0, 0.0, 0.0]
    assert fit["box_min"] == [-0.2, -0.35, -0.35]
    assert fit["box_max"] == [2.2, 0.35, 0.35]
    case = tmp_path / "workspace" / "shortcad"
    block = (case / "system" / "blockMeshDict").read_text(encoding="utf-8")
    assert "(-0.2 -0.35 -0.35)" in block
    assert "(2.2 0.35 0.35)" in block
    snap = (case / "system" / "snappyHexMeshDict").read_text(encoding="utf-8")
    assert "locationInMesh (1 0 0)" in snap
    yaml_text = (case / "case.yaml").read_text(encoding="utf-8")
    assert "radius_m: 0.25" in yaml_text
    assert "length_m: 2" in yaml_text


def test_require_snappy_surfaces_accepts_nonempty_trisurface(tmp_path: Path):
    case = tmp_path / "anon"
    (case / "system").mkdir(parents=True)
    (case / "system" / "snappyHexMeshDict").write_text(
        "geometry { body { type triSurfaceMesh; } }\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="generate_cad_geometry"):
        require_snappy_surfaces(case)
    _write_stub_stl(case / "constant" / "triSurface" / "body.stl", "body")
    assert require_snappy_surfaces(case) == ["body.stl"]


def _write_binary_stl(path: Path, n_tri: int = 1) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    header = b"vCFD binary stl".ljust(80, b"\0")
    payload = header + n_tri.to_bytes(4, "little") + (b"\0" * (50 * n_tri))
    path.write_bytes(payload)


def test_require_snappy_surfaces_accepts_binary_stl(tmp_path: Path):
    case = tmp_path / "binary"
    (case / "system").mkdir(parents=True)
    (case / "system" / "snappyHexMeshDict").write_text(
        "geometry { walls.stl { type triSurfaceMesh; name walls; } }\n",
        encoding="utf-8",
    )
    _write_binary_stl(case / "constant" / "triSurface" / "walls.stl", n_tri=2)
    assert require_snappy_surfaces(case) == ["walls.stl"]


def _record_exec(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    shells: list[str] = []

    def fake_exec(self, cmd, *, timeout, mode):  # noqa: ARG001
        shells.append(cmd[-1])
        return RunResult(0, "Mesh OK.\nnCells: 12\n", cmd, mode)

    monkeypatch.setattr(FoamRunner, "_exec", fake_exec)
    monkeypatch.setattr(
        "vcfd.mcp_server.foam_runner.shutil.which",
        lambda _name: "/usr/bin/docker",
    )
    return shells


def test_docker_mesh_runs_snappy_sequence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    _setup(tmp_path, mode=OpenFOAMMode.MOCK)
    assert srv.create_case(
        name="dockcad",
        template="pipe_cad_3d",
        classification="public_demo",
    )["success"]
    case = tmp_path / "workspace" / "dockcad"
    for patch in ("inlet", "outlet", "walls"):
        _write_stub_stl(case / "constant" / "triSurface" / f"{patch}.stl", patch)

    settings = _setup(tmp_path, mode=OpenFOAMMode.DOCKER)
    shells = _record_exec(monkeypatch)
    result = FoamRunner(settings).run_mesh(case)
    assert result.ok
    joined = "\n".join(shells)
    assert "blockMesh" in shells[0]
    assert "surfaceFeatureExtract" in shells[1]
    assert "snappyHexMesh" in shells[2] and "-overwrite" in shells[2]
    assert joined.index("blockMesh") < joined.index("surfaceFeatureExtract")
    assert joined.index("surfaceFeatureExtract") < joined.index("snappyHexMesh")

    built = FoamRunner(settings).build_mesh_command(case)
    chain = built[-1]
    assert "blockMesh && surfaceFeatureExtract && snappyHexMesh -overwrite" in chain


def test_native_mesh_runs_snappy_sequence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    _setup(tmp_path, mode=OpenFOAMMode.MOCK)
    assert srv.create_case(
        name="natcad",
        template="pipe_cad_3d",
        classification="public_demo",
    )["success"]
    case = tmp_path / "workspace" / "natcad"
    for patch in ("inlet", "outlet", "walls"):
        _write_stub_stl(case / "constant" / "triSurface" / f"{patch}.stl", patch)

    settings = Settings(
        cases_root=tmp_path / "workspace",
        templates_root=REPO / "cases" / "templates",
        jobs_root=tmp_path / "jobs",
        openfoam_mode=OpenFOAMMode.NATIVE,
        default_job_timeout_sec=60,
    )
    shells = _record_exec(monkeypatch)
    result = FoamRunner(settings).run_mesh(case)
    assert result.ok
    assert any("blockMesh" in shell for shell in shells)
    assert any("surfaceFeatureExtract" in shell for shell in shells)
    assert any("snappyHexMesh" in shell and "-overwrite" in shell for shell in shells)
    chain = FoamRunner(settings).build_mesh_command(case)[-1]
    assert "blockMesh && surfaceFeatureExtract && snappyHexMesh -overwrite" in chain


def test_docker_blockmesh_only_does_not_call_snappy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    _setup(tmp_path, mode=OpenFOAMMode.MOCK)
    assert srv.create_case(
        name="dockwedge",
        template="hagen_poiseuille",
        classification="public_demo",
    )["success"]
    case = tmp_path / "workspace" / "dockwedge"
    settings = _setup(tmp_path, mode=OpenFOAMMode.DOCKER)
    shells = _record_exec(monkeypatch)
    result = FoamRunner(settings).run_mesh(case)
    assert result.ok
    assert len(shells) == 1
    assert "blockMesh" in shells[0]
    assert "snappyHexMesh" not in shells[0]
    assert "surfaceFeatureExtract" not in shells[0]


def test_mesh_fails_fast_and_keeps_tail(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    _setup(tmp_path)
    assert srv.create_case(
        name="failcad",
        template="pipe_cad_3d",
        classification="public_demo",
    )["success"]
    assert srv.generate_cad_geometry(case_name="failcad")["success"]

    calls: list[str] = []

    def fake_run(self, case_dir, args, *, timeout=600):  # noqa: ARG001
        calls.append(args[0])
        if args[0] == "surfaceFeatureExtract":
            return RunResult(1, "FEATURE EXTRACT BOOM\nlast line", ["mock", *args], "mock")
        return RunResult(0, f"ok {args[0]}", ["mock", *args], "mock")

    monkeypatch.setattr(FoamRunner, "run", fake_run)
    meshed = srv.generate_mesh(case_name="failcad")
    assert meshed["success"] is False
    assert "surfaceFeatureExtract" in meshed["summary"]
    assert "FEATURE EXTRACT BOOM" in meshed["data"]["output_tail"]
    assert calls == ["blockMesh", "surfaceFeatureExtract"]


def test_fit_pipe_cad_background_noop_without_snappy(tmp_path: Path):
    case = tmp_path / "plain"
    (case / "system").mkdir(parents=True)
    (case / "system" / "blockMeshDict").write_text("keep-me\n", encoding="utf-8")
    assert fit_pipe_cad_background(case, radius_m=0.5, length_m=10.0) is None
    assert (case / "system" / "blockMeshDict").read_text(encoding="utf-8") == "keep-me\n"
