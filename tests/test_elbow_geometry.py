"""Independent 90-degree elbow geometry: watertight patches, ID, bend radius, volume."""

from __future__ import annotations

import math
from pathlib import Path

from vcfd.cad.elbow import (
    BEND_RADIUS_M,
    ID_M,
    ElbowSpec,
    bend_radius_error_m,
    build_elbow_patches,
    is_watertight,
    signed_volume_m3,
    wall_radius_errors_m,
    write_elbow_stls,
)
from vcfd.cad.stl import read_ascii_stl_vertices
from vcfd.mcp_server.snappy import mesh_commands, require_snappy_surfaces

REPO = Path(__file__).resolve().parents[1]
PROJECT = REPO / "cases" / "projects" / "laminar-elbow-90-3d"


def test_published_dimensions() -> None:
    spec = ElbowSpec()
    assert spec.id_m == 0.02664
    assert spec.od_m == 0.03340
    assert spec.wall_m == 0.00338
    assert abs(spec.od_m - 2.0 * spec.wall_m - spec.id_m) < 1e-12
    assert spec.bend_radius_m == 0.0381
    assert spec.nps_m == 0.0254
    assert abs(spec.bend_radius_m - 1.5 * spec.nps_m) < 1e-12
    assert abs(spec.inlet_length_m - 5.0 * ID_M) < 1e-15
    assert abs(spec.outlet_length_m - 10.0 * ID_M) < 1e-15


def test_generated_surface_is_watertight_with_matching_id_bend_and_volume() -> None:
    spec = ElbowSpec()
    patches = build_elbow_patches(spec)
    assert is_watertight(patches)
    radius_errors = wall_radius_errors_m(patches, spec)
    assert radius_errors
    assert max(radius_errors) < 1e-9
    assert bend_radius_error_m(patches, spec) < 5e-5
    volume = signed_volume_m3(patches)
    analytic = spec.analytic_volume_m3
    assert volume > 0.0
    rel = abs(volume - analytic) / analytic
    # Faceted circular sections under-predict the analytic disk area.
    assert rel < 0.01
    assert BEND_RADIUS_M == spec.bend_radius_m


def test_write_elbow_stls_in_metres(tmp_path: Path) -> None:
    counts = write_elbow_stls(tmp_path)
    assert counts["inlet"] > 0
    assert counts["outlet"] > 0
    assert counts["walls"] > 0
    wall_pts = read_ascii_stl_vertices(tmp_path / "walls.stl")
    xs = [p[0] for p in wall_pts]
    ys = [p[1] for p in wall_pts]
    zs = [p[2] for p in wall_pts]
    spec = ElbowSpec()
    (xmin, ymin, zmin), (xmax, ymax, zmax) = spec.bounding_box()
    assert min(xs) >= xmin - 1e-9
    assert max(xs) <= xmax + 1e-9
    assert min(ys) >= ymin - 1e-9
    assert max(ys) <= ymax + 1e-9
    assert min(zs) >= zmin - 1e-9
    assert max(zs) <= zmax + 1e-9
    # Metre scale: the bore diameter is centimetres, not millimetres.
    assert max(zs) - min(zs) < 0.03
    assert math.isclose(max(zs) - min(zs), spec.id_m, rel_tol=0.01)


def test_mock_mode_warns_on_public_elbow_project(tmp_path: Path) -> None:
    from vcfd.config import OpenFOAMMode, Settings
    from vcfd.mcp_server import server as srv

    settings = Settings(
        cases_root=tmp_path / "workspace",
        templates_root=REPO / "cases" / "templates",
        projects_root=REPO / "cases" / "projects",
        jobs_root=tmp_path / "jobs",
        public_demos_file=REPO / "cases" / "public_demos.json",
        openfoam_mode=OpenFOAMMode.MOCK,
        max_concurrent_jobs=4,
        default_job_timeout_sec=60,
        auto_open_paraview=False,
    )
    settings.ensure_dirs()
    srv._init(settings)
    created = srv.create_case(
        name="elbow_mock",
        project="laminar-elbow-90-3d",
        classification="public_demo",
    )
    assert created["success"] is True
    assert any("VCFD_OPENFOAM_MODE" in warning for warning in created["warnings"])
    mesh = srv._generate_mesh_now("elbow_mock")
    assert mesh["success"] is True
    assert any("placeholder" in warning for warning in mesh["warnings"])


def test_committed_project_stls_and_snappy_pipeline() -> None:
    tri = PROJECT / "constant" / "triSurface"
    for name in ("inlet.stl", "outlet.stl", "walls.stl"):
        assert (tri / name).is_file()
    names = require_snappy_surfaces(PROJECT)
    assert set(names) >= {"inlet.stl", "outlet.stl", "walls.stl"}
    steps = mesh_commands(PROJECT)
    assert steps == [
        ["blockMesh"],
        ["surfaceFeatureExtract"],
        ["snappyHexMesh", "-overwrite"],
    ]
    text = (PROJECT / "system" / "snappyHexMeshDict").read_text(encoding="utf-8")
    assert "addLayers       true;" in text
    assert "level (0 0);" in text
    assert "maxConcave 80;" in text
    assert "nSurfaceLayers 2;" in text
    assert "explicitFeatureSnap true;" in text
