#!/usr/bin/env python3
"""Tests for the tools/freecad headless FreeCAD geometry scripts.

Two layers:
  * Pure-Python tests (parameter resolution, unit scaling, STL checks) that run
    without FreeCAD. These are collected by CI through tests/test_freecad_tools.py.
  * FreeCAD integration tests that regenerate the Case Study #4 elbow, a second
    parametric elbow, and exercise the STEP-input path of plain_bore_cleanup.py.
    They are skipped cleanly when freecadcmd is not on PATH.

Run with either:
  python3 tools/freecad/test_job1.py
  pytest tools/freecad/test_job1.py
"""

from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

try:
    import pytest
except ImportError:  # standalone run without pytest: minimal shim
    import contextlib
    import types

    class _Raises(contextlib.AbstractContextManager):
        def __init__(self, exc):
            self.exc = exc

        def __exit__(self, et, ev, tb):
            if et is None:
                raise AssertionError(f"{self.exc.__name__} not raised")
            return issubclass(et, self.exc)

    def _skipif(cond, reason=""):
        def deco(fn):
            fn._skip_reason = reason if cond else None
            return fn

        return deco

    pytest = types.SimpleNamespace(raises=_Raises, mark=types.SimpleNamespace(skipif=_skipif))

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import elbow_generator  # noqa: E402
import mesh_checks  # noqa: E402
import plain_bore_cleanup  # noqa: E402

ELBOW_SCRIPT = SCRIPT_DIR / "elbow_generator.py"
CLEANUP_SCRIPT = SCRIPT_DIR / "plain_bore_cleanup.py"

FREECADCMD = shutil.which("freecadcmd") or shutil.which("FreeCADCmd")
needs_freecad = pytest.mark.skipif(
    FREECADCMD is None, reason="freecadcmd not installed; skipping FreeCAD integration tests"
)

# Reference volume from gpu7/vCFD src/vcfd/cad/elbow.py (default n_theta=48)
CASE4_ELBOW_PY_VOL_M3 = 2.5533639342e-04

CASE4_PARAMS = {
    "nps": "1",
    "schedule": "40",
    "bend_angle_deg": 90.0,
    "bend_radius_type": "long",
    "inlet_length_d": 5.0,
    "outlet_length_d": 10.0,
    "basename": "elbow",
}


# ---------------------------------------------------------------------------
# Pure-Python tests (no FreeCAD required)
# ---------------------------------------------------------------------------


def test_unit_scale_to_m() -> None:
    assert mesh_checks.unit_scale_to_m("m") == 1.0
    assert mesh_checks.unit_scale_to_m(" MM ") == 1e-3
    assert mesh_checks.unit_scale_to_m("in") == 0.0254
    with pytest.raises(ValueError):
        mesh_checks.unit_scale_to_m("furlong")


def test_resolve_case4_geometry() -> None:
    geom = elbow_generator.resolve_geometry_params(dict(CASE4_PARAMS))
    assert math.isclose(geom["id_m"], 0.02664, rel_tol=1e-6)
    assert math.isclose(geom["bend_radius_m"], 0.0381, rel_tol=1e-6)
    assert math.isclose(geom["inlet_length_m"], 5.0 * 0.02664, rel_tol=1e-6)
    assert math.isclose(geom["outlet_length_m"], 10.0 * 0.02664, rel_tol=1e-6)
    expected_cl = 0.1332 + 0.0381 * math.pi / 2 + 0.2664
    assert math.isclose(geom["centerline_length_m"], expected_cl, rel_tol=1e-9)
    assert math.isclose(
        geom["analytic_volume_m3"], math.pi * 0.01332**2 * expected_cl, rel_tol=1e-9
    )


def test_resolve_nps_aliases_and_short_radius() -> None:
    for alias in ("2", "2.0"):
        geom = elbow_generator.resolve_geometry_params(
            {"nps": alias, "schedule": "80", "bend_radius_type": "short"}
        )
        # ASME B36.10 2" Sch 80: OD 60.33 mm, wall 5.54 mm -> ID 49.25 mm
        assert math.isclose(geom["id_m"], 0.04925, rel_tol=1e-6)
        assert math.isclose(geom["bend_radius_m"], 0.0508, rel_tol=1e-6)
    geom = elbow_generator.resolve_geometry_params({"nps": "1-1/2", "schedule": "40"})
    assert geom["nps"] == "1-1/2"


def test_resolve_rejects_bad_inputs() -> None:
    with pytest.raises(ValueError):
        elbow_generator.resolve_geometry_params({"nps": "7", "schedule": "40"})
    with pytest.raises(ValueError):
        elbow_generator.resolve_geometry_params({"nps": "1", "bend_angle_deg": 200.0})
    with pytest.raises(ValueError):
        # Bend radius must exceed the bore radius.
        elbow_generator.resolve_geometry_params({"nps": "1", "bend_radius_m": 0.005})


def _cylinder_tris(radius: float, z0: float, z1: float, n: int = 32):
    """Closed triangulated cylinder (side + two caps), outward normals."""
    import numpy as np

    ang = np.linspace(0.0, 2.0 * math.pi, n, endpoint=False)
    ring = np.stack([radius * np.cos(ang), radius * np.sin(ang)], axis=1)
    tris = []
    for i in range(n):
        j = (i + 1) % n
        b0 = [ring[i][0], ring[i][1], z0]
        b1 = [ring[j][0], ring[j][1], z0]
        t0 = [ring[i][0], ring[i][1], z1]
        t1 = [ring[j][0], ring[j][1], z1]
        tris.append([b0, b1, t1])
        tris.append([b0, t1, t0])
        tris.append([[0.0, 0.0, z0], b1, b0])
        tris.append([[0.0, 0.0, z1], t0, t1])
    return np.asarray(tris, dtype=float)


def _split_cylinder(tris, h):
    import numpy as np

    on_bottom = np.all(np.isclose(tris[:, :, 2], 0.0), axis=1)
    on_top = np.all(np.isclose(tris[:, :, 2], h), axis=1)
    return on_bottom, on_top


def test_check_patches_closed_cylinder() -> None:
    r, h = 0.01, 0.05
    tris = _cylinder_tris(r, 0.0, h)
    on_bottom, on_top = _split_cylinder(tris, h)
    patches = {
        "inlet": tris[on_bottom],
        "outlet": tris[on_top],
        "walls": tris[~(on_bottom | on_top)],
    }
    ports = [
        {"name": "inlet", "point": [0.0, 0.0, 0.0], "normal": [0.0, 0.0, -1.0]},
        {"name": "outlet", "point": [0.0, 0.0, h], "normal": [0.0, 0.0, 1.0]},
    ]
    checks = mesh_checks.check_patches(patches, ports)
    assert checks["watertight"] is True
    assert checks["shell_count"] == 1
    assert checks["boundary_edges"] == 0
    assert checks["non_manifold_edges"] == 0
    assert checks["normals_outward"] is True
    # Tessellated cylinder volume is slightly below the analytic pi r^2 h.
    analytic = math.pi * r * r * h
    assert 0.98 * analytic < checks["volume_m3"] <= analytic * (1 + 1e-9)


def test_check_patches_detects_open_surface() -> None:
    h = 0.05
    tris = _cylinder_tris(0.01, 0.0, h)
    on_bottom, on_top = _split_cylinder(tris, h)
    patches = {
        "inlet": tris[on_bottom],
        "outlet": tris[on_top][:0],
        "walls": tris[~on_bottom & ~on_top],
    }
    ports = [{"name": "inlet", "point": [0.0, 0.0, 0.0], "normal": [0.0, 0.0, -1.0]}]
    checks = mesh_checks.check_patches(patches, ports)
    assert checks["watertight"] is False
    assert checks["boundary_edges"] > 0
    assert checks["all_checks_passed"] is False


def test_fit_circle_2d() -> None:
    import numpy as np

    ang = np.linspace(0.0, 2.0 * math.pi, 40, endpoint=False)
    pts = np.stack([3.0 + 2.5 * np.cos(ang), -1.0 + 2.5 * np.sin(ang)], axis=1)
    cx, cy, radius = plain_bore_cleanup._fit_circle_2d(pts)
    assert math.isclose(cx, 3.0, abs_tol=1e-9)
    assert math.isclose(cy, -1.0, abs_tol=1e-9)
    assert math.isclose(radius, 2.5, abs_tol=1e-9)


def test_defaults_have_no_baked_in_paths() -> None:
    assert plain_bore_cleanup.DEFAULT_PARAMS["input_path"] is None
    assert plain_bore_cleanup.DEFAULT_PARAMS["out_dir"] is None
    assert not Path(elbow_generator.DEFAULT_PARAMS["out_dir"]).is_absolute()


# ---------------------------------------------------------------------------
# FreeCAD integration tests (skipped when freecadcmd is missing)
# ---------------------------------------------------------------------------


def _run_freecad(script: Path, params: dict) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["VCFD_PARAMS"] = json.dumps(params)
    proc = subprocess.run(
        [FREECADCMD or "freecadcmd", str(script)],
        env=env,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, (
        f"freecadcmd failed for {script.name} (rc={proc.returncode}):\n"
        f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    )
    return proc


@needs_freecad
def test_case4_elbow_regeneration() -> None:
    with tempfile.TemporaryDirectory(prefix="vcfd_test_case4_") as tmp:
        out_dir = Path(tmp) / "case4"
        _run_freecad(ELBOW_SCRIPT, {**CASE4_PARAMS, "out_dir": str(out_dir)})

        expected_files = [
            "elbow.step",
            "inlet.stl",
            "outlet.stl",
            "walls.stl",
            "elbow_combined.stl",
            "elbow_report.json",
        ]
        for fname in expected_files:
            fpath = out_dir / fname
            assert fpath.exists() and fpath.stat().st_size > 0, f"Missing or empty: {fpath}"

        combined_txt = (out_dir / "elbow_combined.stl").read_text(encoding="utf-8")
        for patch in ("inlet", "outlet", "walls"):
            assert f"solid {patch}\n" in combined_txt, f"Missing 'solid {patch}' in combined STL"
            assert f"endsolid {patch}\n" in combined_txt, (
                f"Missing 'endsolid {patch}' in combined STL"
            )

        step_txt = (out_dir / "elbow.step").read_text(encoding="utf-8", errors="replace")
        assert "SI_UNIT($,.METRE.)" in step_txt, "STEP file missing SI_UNIT($,.METRE.)"

        report = json.loads((out_dir / "elbow_report.json").read_text(encoding="utf-8"))
        checks = report["checks"]
        geom = report["provenance"]["resolved_geometry"]
        step_exp = report["provenance"]["export_settings"]["step_export"]

        assert report["classification"] == "public"
        assert report["units"] == "m (SI)"
        assert checks["all_checks_passed"] is True
        assert checks["watertight"] is True
        assert checks["closed_shell"] is True
        assert checks["shell_count"] == 1
        assert checks["boundary_edges"] == 0
        assert checks["non_manifold_edges"] == 0
        assert checks["orientation_conflicts"] == 0
        assert checks["normals_outward"] is True

        assert math.isclose(geom["id_m"], 0.02664, rel_tol=1e-6)
        assert math.isclose(geom["bend_radius_m"], 0.0381, rel_tol=1e-6)

        assert math.isclose(
            step_exp["reimport_volume_m3"], geom["analytic_volume_m3"], rel_tol=1e-5
        )

        diff_analytic_pct = (
            abs(checks["volume_m3"] - geom["analytic_volume_m3"])
            / geom["analytic_volume_m3"]
            * 100.0
        )
        diff_elbow_py_pct = (
            abs(checks["volume_m3"] - CASE4_ELBOW_PY_VOL_M3) / CASE4_ELBOW_PY_VOL_M3 * 100.0
        )
        assert diff_analytic_pct < 0.1, f"Analytic volume diff too large: {diff_analytic_pct:.4f}%"
        assert diff_elbow_py_pct < 0.5, f"elbow.py volume diff too large: {diff_elbow_py_pct:.4f}%"

        bb_min = checks["bounding_box_m"]["min"]
        bb_max = checks["bounding_box_m"]["max"]
        assert math.isclose(bb_min[0], 0.0, abs_tol=1e-5)
        assert math.isclose(bb_min[1], -0.01332, abs_tol=1e-4)
        assert math.isclose(bb_max[0], 0.1332 + 0.0381 + 0.01332, abs_tol=1e-4)
        assert math.isclose(bb_max[1], 0.0381 + 0.2664, abs_tol=1e-4)

        assert checks["ports"]["inlet"]["flat_and_outward"] is True
        assert checks["ports"]["outlet"]["flat_and_outward"] is True
        assert checks["ports"]["inlet"]["planarity_max_error_m"] < 1e-5
        assert checks["ports"]["outlet"]["planarity_max_error_m"] < 1e-5


@needs_freecad
def test_parametric_short_radius_45deg() -> None:
    with tempfile.TemporaryDirectory(prefix="vcfd_test_sr45_") as tmp:
        out_dir = Path(tmp) / "sr45"
        params = {
            "nps": "2",
            "schedule": "80",
            "bend_angle_deg": 45.0,
            "bend_radius_type": "short",
            "inlet_length_m": 0.15,
            "outlet_length_m": 0.20,
            "out_dir": str(out_dir),
            "basename": "elbow_2in_sr45",
        }
        _run_freecad(ELBOW_SCRIPT, params)
        report = json.loads((out_dir / "elbow_2in_sr45_report.json").read_text(encoding="utf-8"))
        assert report["checks"]["all_checks_passed"] is True
        geom = report["provenance"]["resolved_geometry"]
        assert math.isclose(geom["id_m"], 0.04925, rel_tol=1e-6)
        assert math.isclose(geom["bend_radius_m"], 0.0508, rel_tol=1e-6)
        assert abs(report["comparison"]["mesh_vs_analytic_pct"]) < 0.2


@needs_freecad
def test_plain_bore_cleanup_on_step() -> None:
    """STEP-input path of plain_bore_cleanup.py on a freshly generated Case 4 elbow STEP."""
    with tempfile.TemporaryDirectory(prefix="vcfd_test_step_cleanup_") as tmp:
        gen_dir = Path(tmp) / "gen"
        _run_freecad(ELBOW_SCRIPT, {**CASE4_PARAMS, "out_dir": str(gen_dir)})
        out_dir = Path(tmp) / "clean_step"
        params = {
            "input_path": str(gen_dir / "elbow.step"),
            "input_units": "m",
            "out_dir": str(out_dir),
            "basename": "case4_step_clean",
            "thread_zone_length": 0.02,
            "classification": "public",
        }
        _run_freecad(CLEANUP_SCRIPT, params)
        report = json.loads((out_dir / "case4_step_clean_report.json").read_text(encoding="utf-8"))
        assert report["checks"]["all_checks_passed"] is True
        # A plain elbow has no threads, so the volume should stay within 0.1%.
        assert abs(report["cleanup_summary"]["volume_change_pct"]) < 0.1


@needs_freecad
def test_cleanup_requires_input_and_out_dir() -> None:
    env = os.environ.copy()
    env["VCFD_PARAMS"] = json.dumps({})
    proc = subprocess.run(
        [FREECADCMD or "freecadcmd", str(CLEANUP_SCRIPT)],
        env=env,
        capture_output=True,
        text=True,
    )
    # freecadcmd exits 0 even when the script raises, so check the message instead.
    assert "input_path is required" in (proc.stdout + proc.stderr)


PURE_TESTS = [
    test_unit_scale_to_m,
    test_resolve_case4_geometry,
    test_resolve_nps_aliases_and_short_radius,
    test_resolve_rejects_bad_inputs,
    test_check_patches_closed_cylinder,
    test_check_patches_detects_open_surface,
    test_fit_circle_2d,
    test_defaults_have_no_baked_in_paths,
]
FREECAD_TESTS = [
    test_case4_elbow_regeneration,
    test_parametric_short_radius_45deg,
    test_plain_bore_cleanup_on_step,
    test_cleanup_requires_input_and_out_dir,
]


def main() -> int:
    passed = skipped = 0
    for fn in PURE_TESTS + FREECAD_TESTS:
        if getattr(fn, "_skip_reason", None):
            print(f"SKIP: {fn.__name__} ({fn._skip_reason})", flush=True)
            skipped += 1
            continue
        print(f"Running {fn.__name__} ...", flush=True)
        fn()
        print(f"  PASS: {fn.__name__}", flush=True)
        passed += 1
    print(f"{passed} passed, {skipped} skipped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
