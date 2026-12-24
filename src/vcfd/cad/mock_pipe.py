"""Placeholder 3-D pipe CAD and meter-scaled ASCII STLs for mock / CI runs."""

from __future__ import annotations

import json
import math
from pathlib import Path

from vcfd.cad.params import DEFAULT_LENGTH_M, DEFAULT_RADIUS_M
from vcfd.cad.stl import Point, Triangle, bounding_box_m, write_ascii_stl

N_THETA = 32
N_AXIAL = 16


def _ring(x: float, radius: float, n_theta: int) -> list[Point]:
    pts: list[Point] = []
    for i in range(n_theta):
        theta = 2.0 * math.pi * i / n_theta
        pts.append((x, radius * math.cos(theta), radius * math.sin(theta)))
    return pts


def _fan(center: Point, ring: list[Point], *, reverse: bool) -> list[Triangle]:
    tris: list[Triangle] = []
    n = len(ring)
    for i in range(n):
        a = ring[i]
        b = ring[(i + 1) % n]
        tris.append((center, b, a) if reverse else (center, a, b))
    return tris


def pipe_patch_triangles(
    radius_m: float = DEFAULT_RADIUS_M,
    length_m: float = DEFAULT_LENGTH_M,
    *,
    n_theta: int = N_THETA,
    n_axial: int = N_AXIAL,
) -> dict[str, list[Triangle]]:
    """Coarse triangulated pipe in meters: inlet at x=0, outlet at x=length, walls."""
    inlet_ring = _ring(0.0, radius_m, n_theta)
    outlet_ring = _ring(length_m, radius_m, n_theta)
    inlet = _fan((0.0, 0.0, 0.0), inlet_ring, reverse=True)
    outlet = _fan((length_m, 0.0, 0.0), outlet_ring, reverse=False)

    walls: list[Triangle] = []
    rings = [_ring(length_m * k / n_axial, radius_m, n_theta) for k in range(n_axial + 1)]
    for k in range(n_axial):
        r0 = rings[k]
        r1 = rings[k + 1]
        for i in range(n_theta):
            j = (i + 1) % n_theta
            walls.append((r0[i], r0[j], r1[j]))
            walls.append((r0[i], r1[j], r1[i]))
    return {"inlet": inlet, "outlet": outlet, "walls": walls}


def _write_mock_cad_markers(
    cad_dir: Path,
    name: str,
    *,
    radius_m: float,
    length_m: float,
) -> tuple[Path, Path]:
    cad_dir.mkdir(parents=True, exist_ok=True)
    fcstd = cad_dir / f"{name}.FCStd"
    step = cad_dir / f"{name}.step"
    fcstd.write_text(
        "vCFD mock FreeCAD document\n"
        f"shape=pipe\nradius_m={radius_m}\nlength_m={length_m}\n"
        "This placeholder is not a real .FCStd archive.\n",
        encoding="utf-8",
    )
    step.write_text(
        "ISO-10303-21;\n"
        "HEADER;\n"
        "FILE_DESCRIPTION(('vCFD mock STEP placeholder'),'2;1');\n"
        f"FILE_NAME('{name}.step','',(''),(''),'vCFD mock','vCFD','');\n"
        "FILE_SCHEMA(('AUTOMOTIVE_DESIGN'));\n"
        "ENDSEC;\n"
        "DATA;\n"
        "ENDSEC;\n"
        "END-ISO-10303-21;\n",
        encoding="utf-8",
    )
    return fcstd, step


def write_mock_pipe(
    case_dir: Path,
    *,
    geometry_name: str,
    radius_m: float,
    length_m: float,
    linear_deflection_mm: float,
    angular_deflection_deg: float,
) -> dict:
    patches = pipe_patch_triangles(radius_m, length_m)
    tri_dir = case_dir / "constant" / "triSurface"
    cad_dir = case_dir / "cad"
    fcstd, step = _write_mock_cad_markers(
        cad_dir, geometry_name, radius_m=radius_m, length_m=length_m
    )

    stl_paths: dict[str, str] = {}
    triangle_counts: dict[str, int] = {}
    all_points: list[Point] = []
    for patch, triangles in patches.items():
        path = tri_dir / f"{patch}.stl"
        triangle_counts[patch] = write_ascii_stl(path, patch, triangles)
        stl_paths[patch] = str(path)
        for tri in triangles:
            all_points.extend(tri)

    volume = math.pi * radius_m * radius_m * length_m
    meta = {
        "shape": "pipe",
        "geometry_name": geometry_name,
        "radius_m": radius_m,
        "length_m": length_m,
        "linear_deflection_mm": linear_deflection_mm,
        "angular_deflection_deg": angular_deflection_deg,
        "axis": "+X",
        "units": "m",
        "mock": True,
        "fcstd_path": str(fcstd),
        "step_path": str(step),
        "stl_paths": stl_paths,
        "patches": ["inlet", "outlet", "walls"],
        "triangle_counts": triangle_counts,
        "bounding_box_m": bounding_box_m(all_points),
        "volume_m3": volume,
    }
    meta_path = cad_dir / f"{geometry_name}.json"
    meta_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    meta["metadata_path"] = str(meta_path)
    return meta
