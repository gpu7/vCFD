#!/usr/bin/env python3
"""Parametric round-pipe elbow fluid volume generator for FreeCAD (headless).

Generates the internal fluid bore (not the pipe wall) of a circular pipe elbow
with straight inlet and outlet legs, exporting:
  - <basename>.step          (SI meters STEP solid)
  - inlet.stl                (ASCII STL, SI meters, solid inlet)
  - outlet.stl               (ASCII STL, SI meters, solid outlet)
  - walls.stl                (ASCII STL, SI meters, solid walls)
  - <basename>_combined.stl  (multi-solid ASCII STL: inlet, outlet, walls)
  - <basename>_report.json   (mesh checks + provenance)

Pipe dimensions table:
  Source: ASME B36.10M-2018, "Welded and Seamless Wrought Steel Pipe",
  Table 1 (Dimensions and Weights of Welded and Seamless Wrought Steel Pipe),
  for NPS 1/2 through NPS 4, Schedules 40 and 80.
  Inside diameter is computed as ID = OD - 2 * wall_thickness.
  Elbow centerline bend radii follow ASME B16.9 ("Factory-Made Wrought
  Buttwelding Fittings"):
    - Long radius (LR):  R_c = 1.5 * NPS
    - Short radius (SR): R_c = 1.0 * NPS

Usage:
  1. Direct headless FreeCAD with inline JSON:
       VCFD_PARAMS='{"nps":"1","schedule":"40","out_dir":"./out"}' freecadcmd elbow_generator.py
  2. Direct headless FreeCAD with JSON config file:
       VCFD_PARAMS_JSON=params.json freecadcmd elbow_generator.py
  3. Standard CLI wrapper via python3 (re-execs freecadcmd):
       python3 elbow_generator.py --nps 1 --schedule 40 --out-dir ./out
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import sys
from pathlib import Path
from typing import Any

# Ensure sibling mesh_checks module is importable under freecadcmd
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from mesh_checks import (  # noqa: E402
    check_patches,
    export_step_meters,
    get_freecad_version,
    in_freecad,
    load_params,
    split_mesh_by_port_planes,
    write_ascii_stl,
    write_combined_ascii_stl,
)

# ---------------------------------------------------------------------------
# Published ASME B36.10M-2018 pipe dimensions (mm) for NPS 1/2" to 4",
# Schedules 40 and 80.
# Format: canonical_nps -> {nps_in, od_mm, wall_mm: {"40": ..., "80": ...}}
# ---------------------------------------------------------------------------
ASME_B36_10_TABLE: dict[str, dict[str, Any]] = {
    "1/2": {
        "nps_in": 0.5,
        "od_mm": 21.34,
        "wall_mm": {"40": 2.77, "80": 3.73},
    },
    "3/4": {
        "nps_in": 0.75,
        "od_mm": 26.67,
        "wall_mm": {"40": 2.87, "80": 3.91},
    },
    "1": {
        "nps_in": 1.0,
        "od_mm": 33.40,
        "wall_mm": {"40": 3.38, "80": 4.55},
    },
    "1-1/4": {
        "nps_in": 1.25,
        "od_mm": 42.16,
        "wall_mm": {"40": 3.56, "80": 4.85},
    },
    "1-1/2": {
        "nps_in": 1.5,
        "od_mm": 48.26,
        "wall_mm": {"40": 3.68, "80": 5.08},
    },
    "2": {
        "nps_in": 2.0,
        "od_mm": 60.33,
        "wall_mm": {"40": 3.91, "80": 5.54},
    },
    "2-1/2": {
        "nps_in": 2.5,
        "od_mm": 73.03,
        "wall_mm": {"40": 5.16, "80": 7.01},
    },
    "3": {
        "nps_in": 3.0,
        "od_mm": 88.90,
        "wall_mm": {"40": 5.49, "80": 7.62},
    },
    "3-1/2": {
        "nps_in": 3.5,
        "od_mm": 101.60,
        "wall_mm": {"40": 5.74, "80": 8.08},
    },
    "4": {
        "nps_in": 4.0,
        "od_mm": 114.30,
        "wall_mm": {"40": 6.02, "80": 8.56},
    },
}

NPS_ALIASES: dict[str, str] = {
    "0.5": "1/2",
    "0.50": "1/2",
    "1/2": "1/2",
    "0.75": "3/4",
    "3/4": "3/4",
    "1": "1",
    "1.0": "1",
    "1.25": "1-1/4",
    "1-1/4": "1-1/4",
    "1 1/4": "1-1/4",
    "1.5": "1-1/2",
    "1.50": "1-1/2",
    "1-1/2": "1-1/2",
    "1 1/2": "1-1/2",
    "2": "2",
    "2.0": "2",
    "2.5": "2-1/2",
    "2.50": "2-1/2",
    "2-1/2": "2-1/2",
    "2 1/2": "2-1/2",
    "3": "3",
    "3.0": "3",
    "3.5": "3-1/2",
    "3.50": "3-1/2",
    "3-1/2": "3-1/2",
    "3 1/2": "3-1/2",
    "4": "4",
    "4.0": "4",
}

DEFAULT_PARAMS: dict[str, Any] = {
    "nps": "1",
    "id_m": None,
    "schedule": "40",
    "bend_angle_deg": 90.0,
    "bend_radius_type": "long",  # "long" (1.5*NPS) or "short" (1.0*NPS)
    "bend_radius_m": None,
    "inlet_length_d": 5.0,
    "inlet_length_m": None,
    "outlet_length_d": 10.0,
    "outlet_length_m": None,
    "out_dir": "elbow_out",  # relative to the current working directory
    "basename": "elbow",
    "linear_deflection_m": 0.00005,  # 0.05 mm
    "angular_deflection_deg": 5.0,
    "classification": "public",
}


def build_cli_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Parametric FreeCAD elbow fluid-volume generator.")
    p.add_argument("--nps", type=str, help="Nominal pipe size (1/2 to 4, e.g. '1', '1-1/2', '2').")
    p.add_argument(
        "--id-m", dest="id_m", type=float, help="Explicit bore ID in meters (overrides NPS table)."
    )
    p.add_argument("--schedule", type=str, choices=["40", "80"], help="Pipe schedule (40 or 80).")
    p.add_argument(
        "--bend-angle-deg",
        dest="bend_angle_deg",
        type=float,
        help="Bend angle in degrees (default 90).",
    )
    p.add_argument(
        "--bend-radius-type",
        dest="bend_radius_type",
        choices=["long", "short"],
        help="ASME B16.9 bend radius: long (1.5*NPS) or short (1.0*NPS).",
    )
    p.add_argument(
        "--bend-radius-m",
        dest="bend_radius_m",
        type=float,
        help="Explicit centerline bend radius in meters.",
    )
    p.add_argument(
        "--inlet-length-d",
        dest="inlet_length_d",
        type=float,
        help="Inlet leg length in multiples of ID.",
    )
    p.add_argument(
        "--inlet-length-m",
        dest="inlet_length_m",
        type=float,
        help="Explicit inlet leg length in meters.",
    )
    p.add_argument(
        "--outlet-length-d",
        dest="outlet_length_d",
        type=float,
        help="Outlet leg length in multiples of ID.",
    )
    p.add_argument(
        "--outlet-length-m",
        dest="outlet_length_m",
        type=float,
        help="Explicit outlet leg length in meters.",
    )
    p.add_argument("--out-dir", dest="out_dir", type=str, help="Output directory.")
    p.add_argument("--basename", type=str, help="Output file basename (default 'elbow').")
    p.add_argument(
        "--linear-deflection-m",
        dest="linear_deflection_m",
        type=float,
        help="STL tessellation linear deflection in meters.",
    )
    p.add_argument(
        "--angular-deflection-deg",
        dest="angular_deflection_deg",
        type=float,
        help="STL tessellation angular deflection in degrees.",
    )
    return p


def resolve_geometry_params(params: dict[str, Any]) -> dict[str, Any]:
    """Resolve NPS/schedule/explicit overrides into SI-meter dimensions."""
    sched = str(params.get("schedule", "40")).strip()
    nps_raw = params.get("nps")
    id_override = params.get("id_m")

    nps_canonical = None
    nps_m = None
    od_m = None
    wall_m = None

    if id_override is not None:
        id_m = float(id_override)
        if id_m <= 0:
            raise ValueError("id_m must be positive.")
        if nps_raw is not None:
            key = str(nps_raw).strip().replace('"', "")
            if key in NPS_ALIASES:
                nps_canonical = NPS_ALIASES[key]
                nps_m = ASME_B36_10_TABLE[nps_canonical]["nps_in"] * 0.0254
    else:
        if nps_raw is None:
            raise ValueError("Either 'nps' or 'id_m' must be provided.")
        key = str(nps_raw).strip().replace('"', "")
        if key not in NPS_ALIASES:
            raise ValueError(
                f"NPS {nps_raw!r} not in ASME B36.10 table. Supported: {list(ASME_B36_10_TABLE.keys())}"
            )
        nps_canonical = NPS_ALIASES[key]
        row = ASME_B36_10_TABLE[nps_canonical]
        if sched not in row["wall_mm"]:
            raise ValueError(f"Schedule {sched!r} not supported. Supported: 40, 80.")
        nps_m = row["nps_in"] * 0.0254
        od_m = row["od_mm"] * 1e-3
        wall_m = row["wall_mm"][sched] * 1e-3
        id_m = round(od_m - 2.0 * wall_m, 8)

    angle_deg = float(params.get("bend_angle_deg", 90.0))
    if not (1.0 <= angle_deg <= 180.0):
        raise ValueError("bend_angle_deg must be in [1, 180].")

    br_override = params.get("bend_radius_m")
    br_type = str(params.get("bend_radius_type", "long")).strip().lower()
    if br_override is not None:
        bend_radius_m = float(br_override)
    else:
        mult = 1.5 if br_type == "long" else (1.0 if br_type == "short" else None)
        if mult is None:
            raise ValueError("bend_radius_type must be 'long' or 'short'.")
        ref_size_m = nps_m if nps_m is not None else id_m
        bend_radius_m = round(mult * ref_size_m, 8)

    radius_m = 0.5 * id_m
    if bend_radius_m <= radius_m:
        raise ValueError(
            f"bend_radius_m ({bend_radius_m}) must be strictly greater than bore radius ({radius_m})."
        )

    if params.get("inlet_length_m") is not None:
        inlet_length_m = float(params["inlet_length_m"])
    else:
        inlet_length_m = float(params.get("inlet_length_d", 5.0)) * id_m

    if params.get("outlet_length_m") is not None:
        outlet_length_m = float(params["outlet_length_m"])
    else:
        outlet_length_m = float(params.get("outlet_length_d", 10.0)) * id_m

    if inlet_length_m <= 0 or outlet_length_m <= 0:
        raise ValueError("inlet_length_m and outlet_length_m must be positive.")

    theta = math.radians(angle_deg)
    centerline_length_m = inlet_length_m + bend_radius_m * theta + outlet_length_m
    analytic_volume_m3 = math.pi * (radius_m**2) * centerline_length_m

    return {
        "nps": nps_canonical,
        "schedule": sched if id_override is None else None,
        "nps_m": nps_m,
        "od_m": od_m,
        "wall_m": wall_m,
        "id_m": id_m,
        "radius_m": radius_m,
        "bend_angle_deg": angle_deg,
        "bend_radius_type": br_type if br_override is None else "explicit",
        "bend_radius_m": bend_radius_m,
        "inlet_length_m": inlet_length_m,
        "outlet_length_m": outlet_length_m,
        "centerline_length_m": centerline_length_m,
        "analytic_volume_m3": analytic_volume_m3,
        "analytic_volume_cm3": analytic_volume_m3 * 1e6,
    }


def generate_elbow(params: dict[str, Any]) -> dict[str, Any]:
    import FreeCAD
    import MeshPart
    import numpy as np
    import Part

    geom = resolve_geometry_params(params)
    out_dir = Path(params["out_dir"]).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    basename = str(params["basename"])

    # Build in mm (FreeCAD's native kernel unit) for optimal OCCT tolerances
    r_mm = geom["radius_m"] * 1000.0
    rc_mm = geom["bend_radius_m"] * 1000.0
    l_in_mm = geom["inlet_length_m"] * 1000.0
    l_out_mm = geom["outlet_length_m"] * 1000.0
    theta = math.radians(geom["bend_angle_deg"])

    # Coordinate frame matching src/vcfd/cad/elbow.py:
    # - Inlet at (0, 0, 0), outward normal (-1, 0, 0), flow along +X
    # - Bend center at (L_in, R_c, 0), sweeping CCW in XY plane by theta
    # - Outlet tangent (cos(theta), sin(theta), 0)
    p0 = FreeCAD.Vector(0.0, 0.0, 0.0)
    p1 = FreeCAD.Vector(l_in_mm, 0.0, 0.0)
    bc = FreeCAD.Vector(l_in_mm, rc_mm, 0.0)
    p_mid = FreeCAD.Vector(
        bc.x + rc_mm * math.sin(0.5 * theta),
        bc.y - rc_mm * math.cos(0.5 * theta),
        0.0,
    )
    p2 = FreeCAD.Vector(
        bc.x + rc_mm * math.sin(theta),
        bc.y - rc_mm * math.cos(theta),
        0.0,
    )
    t_out = FreeCAD.Vector(math.cos(theta), math.sin(theta), 0.0)
    p3 = p2 + t_out * l_out_mm

    e_in = Part.makeLine(p0, p1)
    e_bend = Part.Arc(p1, p_mid, p2).toShape()
    e_out = Part.makeLine(p2, p3)
    spine = Part.Wire([e_in, e_bend, e_out])

    profile = Part.Wire([Part.makeCircle(r_mm, p0, FreeCAD.Vector(1.0, 0.0, 0.0))])
    solid_mm = spine.makePipeShell([profile], True, True)
    if not solid_mm.isValid() or not solid_mm.isClosed():
        raise RuntimeError("Generated FreeCAD elbow BRep solid is not valid/closed.")

    # Export STEP in SI meters
    step_path = out_dir / f"{basename}.step"
    step_info = export_step_meters(solid_mm, step_path)

    # Tessellate to Mesh (in mm), then scale explicitly by 1e-3 to SI meters
    lin_defl_m = float(params["linear_deflection_m"])
    ang_defl_deg = float(params["angular_deflection_deg"])
    mesh_mm = MeshPart.meshFromShape(
        Shape=solid_mm,
        LinearDeflection=lin_defl_m * 1000.0,
        AngularDeflection=math.radians(ang_defl_deg),
        Relative=False,
    )
    tris_m = (
        np.array([[[p[0], p[1], p[2]] for p in f.Points] for f in mesh_mm.Facets], dtype=np.float64)
        * 1e-3
    )

    ports_m = [
        {
            "name": "inlet",
            "point": [0.0, 0.0, 0.0],
            "normal": [-1.0, 0.0, 0.0],
            "radius_m": geom["radius_m"],
        },
        {
            "name": "outlet",
            "point": [p3.x * 1e-3, p3.y * 1e-3, p3.z * 1e-3],
            "normal": [t_out.x, t_out.y, t_out.z],
            "radius_m": geom["radius_m"],
        },
    ]

    patches = split_mesh_by_port_planes(tris_m, ports_m, dist_tol_m=1e-5, normal_cos_min=0.99)

    inlet_path = out_dir / "inlet.stl"
    outlet_path = out_dir / "outlet.stl"
    walls_path = out_dir / "walls.stl"
    combined_path = out_dir / f"{basename}_combined.stl"

    write_ascii_stl(inlet_path, "inlet", patches["inlet"])
    write_ascii_stl(outlet_path, "outlet", patches["outlet"])
    write_ascii_stl(walls_path, "walls", patches["walls"])
    write_combined_ascii_stl(combined_path, patches)

    checks = check_patches(patches, ports_m)
    vol_diff_vs_analytic_pct = (
        (checks["volume_m3"] - geom["analytic_volume_m3"]) / geom["analytic_volume_m3"] * 100.0
    )

    report = {
        "classification": params.get("classification", "public"),
        "units": "m (SI)",
        "provenance": {
            "script": str(Path(__file__).resolve()),
            "timestamp_utc": dt.datetime.now(dt.UTC).isoformat(),
            "freecad_version": get_freecad_version(),
            "input_parameters": params,
            "resolved_geometry": geom,
            "export_settings": {
                "stl_format": "ASCII",
                "stl_units": "m",
                "internal_kernel_units": "mm (scaled by 1e-3 to m on export)",
                "linear_deflection_m": lin_defl_m,
                "angular_deflection_deg": ang_defl_deg,
                "step_export": step_info,
            },
        },
        "outputs": {
            "step": str(step_path),
            "inlet_stl": str(inlet_path),
            "outlet_stl": str(outlet_path),
            "walls_stl": str(walls_path),
            "combined_stl": str(combined_path),
        },
        "comparison": {
            "analytic_volume_m3": geom["analytic_volume_m3"],
            "analytic_volume_cm3": geom["analytic_volume_cm3"],
            "brep_volume_m3": step_info["brep_volume_m3"],
            "brep_vs_analytic_pct": (
                (step_info["brep_volume_m3"] - geom["analytic_volume_m3"])
                / geom["analytic_volume_m3"]
                * 100.0
            ),
            "mesh_vs_analytic_pct": vol_diff_vs_analytic_pct,
        },
        "checks": checks,
    }

    report_path = out_dir / f"{basename}_report.json"
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote Case outputs to {out_dir}")
    print(
        f"  volume={checks['volume_cm3']:.4f} cm3 (analytic={geom['analytic_volume_cm3']:.4f} cm3, "
        f"diff={vol_diff_vs_analytic_pct:+.4f}%), facets={checks['patch_facet_counts']}, "
        f"all_checks_passed={checks['all_checks_passed']}"
    )
    return report


def main() -> None:
    params = load_params(DEFAULT_PARAMS, __file__, build_cli_parser)
    generate_elbow(params)


if __name__ == "__main__" or (
    in_freecad() and any(Path(a).name == Path(__file__).name for a in sys.argv)
):
    main()
