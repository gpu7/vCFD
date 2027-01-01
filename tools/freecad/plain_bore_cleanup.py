#!/usr/bin/env python3
"""Plain-bore port cleanup script for imported pipe-fitting fluid volumes (FreeCAD headless).

Smooths threaded or irregular port ends on an imported STEP or STL fluid volume:
  1. Loads STEP or STL with explicit unit scaling to SI meters.
  2. Locates each port's flat plane, outward normal, and leg axis (from arguments
     or auto-detected as the two largest flat planar faces).
  3. Profiles cross-sectional radius variance along each leg inward from the port
     plane to locate the thread/irregular zone and plain-bore band.
  4. Measures the plain-bore radius and refined axis center directly from the
     geometry just inboard of the threads (least-squares circle fit).
  5. Cuts each leg at the last plain-bore station and unions/extrudes a straight
     plain-bore cylinder out to the original port plane with zero step or sliver.
  6. Exports a SI-meter STEP solid, named ASCII STLs (inlet.stl, outlet.stl,
     walls.stl), a combined multi-solid ASCII STL, and a JSON report with
     measured radii, cut stations, volume before/after, checks, and provenance.

Usage:
  1. Direct headless FreeCAD with inline JSON:
       VCFD_PARAMS='{"input_path":"in.stl","input_units":"mm","out_dir":"./out"}' freecadcmd plain_bore_cleanup.py
  2. Direct headless FreeCAD with JSON config file:
       VCFD_PARAMS_JSON=cleanup.json freecadcmd plain_bore_cleanup.py
  3. Standard CLI wrapper via python3 (re-execs freecadcmd):
       python3 plain_bore_cleanup.py --input in.stl --input-units mm --out-dir ./out
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

import numpy as np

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
    unit_scale_to_m,
    write_ascii_stl,
    write_combined_ascii_stl,
)

DEFAULT_PARAMS: dict[str, Any] = {
    "input_path": None,  # required: path to the input .stl/.step/.stp fluid volume
    "input_units": "mm",
    "out_dir": None,  # required: output directory
    "basename": "plainbore",
    "ports": None,  # optional list of {"point":[x,y,z],"normal":[nx,ny,nz],"name":"inlet"|"outlet"} in input_units
    "swap_ports": False,
    "thread_zone_length": None,  # optional float or [len0, len1] in input_units
    "axial_rings": 4,
    "linear_deflection_m": 0.00005,
    "angular_deflection_deg": 5.0,
    "classification": None,  # auto-detected ("internal" for vendor paths, else "public")
}


def build_cli_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Plain-bore cleanup for imported pipe-fitting fluid volumes."
    )
    p.add_argument(
        "--input", dest="input_path", type=str, required=True, help="Input STEP or STL path."
    )
    p.add_argument(
        "--input-units",
        dest="input_units",
        type=str,
        default="mm",
        help="Input units: mm, m, or in.",
    )
    p.add_argument("--out-dir", dest="out_dir", type=str, required=True, help="Output directory.")
    p.add_argument("--basename", type=str, default="plainbore", help="Output file basename.")
    p.add_argument(
        "--swap-ports",
        dest="swap_ports",
        action="store_true",
        help="Swap auto-assigned inlet and outlet roles.",
    )
    p.add_argument(
        "--thread-zone-length",
        dest="thread_zone_length",
        type=float,
        help="Optional thread-zone length in input units.",
    )
    p.add_argument(
        "--axial-rings",
        dest="axial_rings",
        type=int,
        default=4,
        help="Axial ring subdivisions on reconstructed plain-bore legs.",
    )
    p.add_argument(
        "--classification",
        type=str,
        choices=["internal", "public"],
        help="Data classification label.",
    )
    return p


def _ortho_basis(normal: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    n = normal / np.linalg.norm(normal)
    ref = np.array([1.0, 0.0, 0.0]) if abs(n[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    u = np.cross(n, ref)
    u = u / np.linalg.norm(u)
    v = np.cross(n, u)
    return u, v


def _fit_circle_2d(pts_2d: np.ndarray) -> tuple[float, float, float]:
    """Algebraic least-squares circle fit (Kasa method) returning (uc, vc, radius)."""
    u = pts_2d[:, 0]
    v = pts_2d[:, 1]
    A = np.column_stack([2.0 * u, 2.0 * v, np.ones_like(u)])
    b = u * u + v * v
    sol, _, _, _ = np.linalg.lstsq(A, b, rcond=None)
    uc, vc, c = float(sol[0]), float(sol[1]), float(sol[2])
    r = math.sqrt(max(uc * uc + vc * vc + c, 0.0))
    return uc, vc, r


def _slice_plane_points(tris: np.ndarray, origin: np.ndarray, normal: np.ndarray) -> np.ndarray:
    """Intersect triangles (N, 3, 3) with plane (p - origin).normal = 0."""
    d = np.einsum("ijk,k->ij", tris - origin, normal)
    pts_list = []
    for i, j in ((0, 1), (1, 2), (2, 0)):
        di, dj = d[:, i], d[:, j]
        cross = (di * dj < 0.0) | ((di == 0.0) & (dj != 0.0))
        if np.any(cross):
            t = di[cross] / (di[cross] - dj[cross])
            p = tris[cross, i] + t[:, None] * (tris[cross, j] - tris[cross, i])
            pts_list.append(p)
    if not pts_list:
        return np.empty((0, 3), dtype=np.float64)
    return np.vstack(pts_list)


def detect_ports_from_tris(tris_mm: np.ndarray, swap_ports: bool = False) -> list[dict[str, Any]]:
    """Auto-detect the two largest flat planar faces as ports."""
    e1 = tris_mm[:, 1] - tris_mm[:, 0]
    e2 = tris_mm[:, 2] - tris_mm[:, 0]
    cross = np.cross(e1, e2)
    areas = 0.5 * np.linalg.norm(cross, axis=1)
    valid = areas > 1e-12
    normals = np.zeros_like(cross)
    normals[valid] = cross[valid] / (2.0 * areas[valid, None])
    centroids = tris_mm.mean(axis=1)
    ds = np.einsum("ij,ij->i", normals, centroids)

    # Cluster by (rounded normal, rounded plane offset)
    groups: dict[tuple[float, float, float, float], list[Any]] = defaultdict(
        lambda: [0, 0.0, np.zeros(3), np.zeros(3)]
    )
    for i in range(len(tris_mm)):
        if not valid[i]:
            continue
        n = normals[i]
        key = (
            round(float(n[0]), 2),
            round(float(n[1]), 2),
            round(float(n[2]), 2),
            round(float(ds[i]), 1),
        )
        g = groups[key]
        g[0] += 1
        g[1] += float(areas[i])
        g[2] += n * areas[i]
        g[3] += centroids[i] * areas[i]

    ranked = sorted(groups.values(), key=lambda g: g[1], reverse=True)
    if len(ranked) < 2:
        raise RuntimeError("Could not auto-detect two flat port planes.")

    detected = []
    for cnt, area, nsum, csum in ranked[:2]:
        n = nsum / np.linalg.norm(nsum)
        c = csum / area
        r_eq = math.sqrt(area / math.pi)
        detected.append(
            {
                "point_mm": c,
                "normal": n,
                "area_mm2": area,
                "r_eq_mm": r_eq,
                "facet_count": cnt,
            }
        )

    # Deterministic inlet/outlet assignment: lower-Z (horizontal) = inlet, higher-Z = outlet
    detected.sort(
        key=lambda p: (
            round(float(p["point_mm"][2]), 3),
            round(float(p["point_mm"][1]), 3),
            round(float(p["point_mm"][0]), 3),
        )
    )
    roles = ["outlet", "inlet"] if swap_ports else ["inlet", "outlet"]
    for port, role in zip(detected, roles):
        port["name"] = role
    return detected


def analyze_port_leg(
    tris_mm: np.ndarray,
    port: dict[str, Any],
    thread_zone_mm: float | None = None,
) -> dict[str, Any]:
    """Locate thread zone, measure plain-bore radius & axis, and select cut station."""
    c_init = np.asarray(port["point_mm"], dtype=np.float64)
    n = np.asarray(port["normal"], dtype=np.float64)
    n = n / np.linalg.norm(n)
    r_eq = float(port.get("r_eq_mm", 0.0))

    # Estimate r_eq if user supplied port plane without area
    if r_eq <= 0.0:
        pts0 = _slice_plane_points(tris_mm, c_init - 0.1 * n, n)
        r_eq = float(np.median(np.linalg.norm(pts0 - (c_init - 0.1 * n), axis=1)))

    bb_size = tris_mm.reshape(-1, 3).max(axis=0) - tris_mm.reshape(-1, 3).min(axis=0)
    s_max = min(3.0 * r_eq, 0.6 * float(np.max(bb_size)))
    ds = 0.25  # mm
    std_thresh = max(0.011, 0.00065 * r_eq)  # mm

    stations = []
    for s in np.arange(ds, s_max, ds):
        orig = c_init - s * n
        pts = _slice_plane_points(tris_mm, orig, n)
        if len(pts) < 12:
            continue
        rel = pts - orig
        r = np.linalg.norm(rel, axis=1)
        mask = (r > 0.3 * r_eq) & (r < 1.5 * r_eq)
        rs = r[mask]
        if len(rs) < 12:
            continue
        stations.append(
            {
                "s_mm": float(s),
                "r_min": float(rs.min()),
                "r_med": float(np.median(rs)),
                "r_max": float(rs.max()),
                "r_std": float(rs.std()),
            }
        )

    if not stations:
        raise RuntimeError(f"No valid cross-sections found along port {port['name']}.")

    # Find plain-bore band
    start_s = float(thread_zone_mm) if thread_zone_mm is not None else 0.0
    pb_band: list[dict[str, Any]] = []
    in_band = False
    for st in stations:
        if st["s_mm"] < start_s:
            continue
        if st["r_std"] <= std_thresh:
            in_band = True
            pb_band.append(st)
        elif in_band:
            # Left the plain-bore band (entering the bend)
            break

    if not pb_band:
        # Fallback: pick minimum-std station past start_s
        candidates = [st for st in stations if st["s_mm"] >= start_s]
        best = min(candidates, key=lambda st: st["r_std"])
        pb_band = [best]

    s_pb_start = pb_band[0]["s_mm"]
    s_pb_end = pb_band[-1]["s_mm"]

    # Measure exact plain-bore radius & refined axis center from actual mesh vertices
    # in the plain-bore band (avoids chord-sagitta bias of sliced cylinder edges)
    u_vec, v_vec = _ortho_basis(n)
    all_verts = tris_mm.reshape(-1, 3)
    rel_v = all_verts - c_init
    s_v = -np.dot(rel_v, n)
    perp_v = rel_v + np.outer(s_v, n)
    r_v = np.linalg.norm(perp_v, axis=1)

    # Search slightly around [s_pb_start, s_pb_end] to capture the plain-bore vertex ring(s)
    # Note: inboard end ring may sit up to 0.3 mm past the last 0.25-mm slice station
    # Capture plain-bore cylinder vertices strictly within the plain-bore band
    # (and up to 0.25 mm inboard to include the end ring of long cylinder facets)
    ring_mask = (
        (s_v >= s_pb_start - 0.15)
        & (s_v <= s_pb_end + 0.25)
        & (r_v > 0.5 * r_eq)
        & (r_v < 1.35 * r_eq)
    )
    ring_pts = all_verts[ring_mask]
    # Deduplicate vertices
    if len(ring_pts) > 0:
        _, uniq_idx = np.unique(np.round(ring_pts, 4), axis=0, return_index=True)
        ring_pts = ring_pts[uniq_idx]

    if len(ring_pts) >= 12:
        rel_r = ring_pts - c_init
        pts_2d = np.column_stack([np.dot(rel_r, u_vec), np.dot(rel_r, v_vec)])
        # Trim any radial outliers (e.g. first bend-transition vertices) using MAD around median radius
        r_tmp = np.hypot(pts_2d[:, 0], pts_2d[:, 1])
        r_med_tmp = float(np.median(r_tmp))
        inliers = np.abs(r_tmp - r_med_tmp) <= max(0.005, 0.0003 * r_med_tmp)
        if int(inliers.sum()) >= 12:
            pts_2d = pts_2d[inliers]
            ring_pts = ring_pts[inliers]
        uc, vc, r_bore = _fit_circle_2d(pts_2d)
        axis_pt = c_init + uc * u_vec + vc * v_vec
        fit_residuals = np.abs(np.hypot(pts_2d[:, 0] - uc, pts_2d[:, 1] - vc) - r_bore)
        radius_source = f"circle_fit_on_{len(ring_pts)}_plain_bore_vertices"
        fit_std_mm = float(fit_residuals.std())
    else:
        # Fallback to circumscribed radius from cross-section slices
        r_bore = float(np.median([st["r_max"] for st in pb_band]))
        axis_pt = c_init.copy()
        radius_source = "cross_section_circumscribed_max"
        fit_std_mm = float(np.median([st["r_std"] for st in pb_band]))

    # Choose cut station at the last plain-bore station s_pb_end
    s_cut = float(s_pb_end)

    return {
        "name": port["name"],
        "port_plane_point_mm": axis_pt,
        "outward_normal": n,
        "port_r_eq_before_mm": r_eq,
        "thread_zone_end_mm": float(s_pb_start),
        "plain_bore_end_mm": float(s_pb_end),
        "cut_station_s_mm": s_cut,
        "cut_plane_point_mm": axis_pt - s_cut * n,
        "measured_radius_mm": float(r_bore),
        "measured_radius_m": float(r_bore) * 1e-3,
        "radius_measurement_source": radius_source,
        "radius_fit_std_mm": fit_std_mm,
        "plain_bore_station_count": len(pb_band),
    }


def _clip_tris_against_plane(
    tris: np.ndarray,
    plane_pt: np.ndarray,
    outward_n: np.ndarray,
    eps: float = 1e-7,
) -> np.ndarray:
    """Keep the half-space (p - plane_pt).outward_n <= 0, splitting straddling triangles."""
    d = np.einsum("ijk,k->ij", tris - plane_pt, outward_n)
    d = np.where(np.abs(d) < eps, 0.0, d)

    keep_all = np.all(d <= 0.0, axis=1)
    drop_all = np.all(d >= 0.0, axis=1) & np.any(d > 0.0, axis=1)
    straddle = (~keep_all) & (~drop_all)

    out_parts = [tris[keep_all]]
    split_tris = []
    for tri, dt in zip(tris[straddle], d[straddle]):
        inside_idx = [i for i in range(3) if dt[i] <= 0.0]
        outside_idx = [i for i in range(3) if dt[i] > 0.0]
        if len(inside_idx) == 1:
            # Rotate indices so i0 is the sole inside vertex, preserving cyclic order
            i0 = inside_idx[0]
            i1 = (i0 + 1) % 3
            i2 = (i0 + 2) % 3
            t1 = dt[i0] / (dt[i0] - dt[i1])
            t2 = dt[i0] / (dt[i0] - dt[i2])
            p1 = tri[i0] + t1 * (tri[i1] - tri[i0])
            p2 = tri[i0] + t2 * (tri[i2] - tri[i0])
            split_tris.append(np.array([tri[i0], p1, p2]))
        elif len(inside_idx) == 2:
            # Rotate indices so i2 is the sole outside vertex, preserving cyclic order
            i2 = outside_idx[0]
            i0 = (i2 + 1) % 3
            i1 = (i2 + 2) % 3
            t0 = dt[i0] / (dt[i0] - dt[i2])
            t1 = dt[i1] / (dt[i1] - dt[i2])
            p0 = tri[i0] + t0 * (tri[i2] - tri[i0])
            p1 = tri[i1] + t1 * (tri[i2] - tri[i1])
            split_tris.append(np.array([tri[i0], tri[i1], p1]))
            split_tris.append(np.array([tri[i0], p1, p0]))

    if split_tris:
        out_parts.append(np.array(split_tris, dtype=np.float64))
    return np.vstack(out_parts)


def _extend_cut_port_mesh(
    tris_mm: np.ndarray,
    leg_info: dict[str, Any],
    axial_rings: int = 4,
    quant_dec: int = 5,
) -> np.ndarray:
    """Clip mesh at cut station and extrude the plain-bore boundary ring out to the port plane."""
    cut_pt = leg_info["cut_plane_point_mm"]
    port_pt = leg_info["port_plane_point_mm"]
    n = leg_info["outward_normal"]
    s_cut = leg_info["cut_station_s_mm"]
    r_bore = leg_info["measured_radius_mm"]

    clipped = _clip_tris_against_plane(tris_mm, cut_pt, n)

    # Find directed boundary edges lying on the cut plane
    scale = 10**quant_dec
    q = np.rint(clipped * scale).astype(np.int64)
    directed: dict[
        tuple[tuple[int, int, int], tuple[int, int, int]], tuple[np.ndarray, np.ndarray]
    ] = {}
    edge_counts: dict[tuple[tuple[int, int, int], tuple[int, int, int]], int] = defaultdict(int)

    for ti in range(len(clipped)):
        qs = [
            (int(q[ti, 0, 0]), int(q[ti, 0, 1]), int(q[ti, 0, 2])),
            (int(q[ti, 1, 0]), int(q[ti, 1, 1]), int(q[ti, 1, 2])),
            (int(q[ti, 2, 0]), int(q[ti, 2, 1]), int(q[ti, 2, 2])),
        ]
        for a_i, b_i in ((0, 1), (1, 2), (2, 0)):
            qa, qb = qs[a_i], qs[b_i]
            if qa == qb:
                continue
            edge_counts[(qa, qb)] += 1
            directed[(qa, qb)] = (clipped[ti, a_i], clipped[ti, b_i])

    # Open boundary edges on the cut plane (within 1e-3 mm of cut plane and near this leg)
    next_map: dict[tuple[int, int, int], tuple[int, int, int]] = {}
    q_to_pt: dict[tuple[int, int, int], np.ndarray] = {}
    for (qa, qb), cnt in edge_counts.items():
        if cnt == 1 and edge_counts.get((qb, qa), 0) == 0:
            pa, pb = directed[(qa, qb)]
            da = abs(float(np.dot(pa - cut_pt, n)))
            db = abs(float(np.dot(pb - cut_pt, n)))
            ra = float(np.linalg.norm(pa - cut_pt))
            rb = float(np.linalg.norm(pb - cut_pt))
            if da < 1e-2 and db < 1e-2 and ra < 1.5 * r_bore and rb < 1.5 * r_bore:
                next_map[qa] = qb
                q_to_pt[qa] = pa
                q_to_pt[qb] = pb

    if not next_map:
        raise RuntimeError(f"No open cut-plane boundary loop found for port {leg_info['name']}.")

    # Trace closed loop(s)
    visited: set[tuple[int, int, int]] = set()
    loops: list[list[np.ndarray]] = []
    for start in list(next_map.keys()):
        if start in visited:
            continue
        loop_pts = []
        cur = start
        while cur not in visited and cur in next_map:
            visited.add(cur)
            loop_pts.append(q_to_pt[cur])
            cur = next_map[cur]
        if len(loop_pts) >= 3:
            loops.append(loop_pts)

    if len(loops) != 1:
        raise RuntimeError(
            f"Expected 1 closed cut boundary loop for port {leg_info['name']}, found {len(loops)}."
        )

    base_ring = np.array(loops[0], dtype=np.float64)
    k = len(base_ring)

    # Build straight cylindrical extension along +n from s_cut to s = 0
    # Keeping exact base_ring vertices at ring 0 guarantees zero step & zero sliver.
    n_steps = max(1, int(axial_rings))
    rings = [base_ring + (s_cut * step / n_steps) * n for step in range(n_steps + 1)]

    added_tris: list[np.ndarray] = []
    # Side quads: existing inboard triangle has directed edge (u -> v), so adjacent
    # extension quad must use (v -> u) for consistent outward orientation.
    for r_idx in range(n_steps):
        r0 = rings[r_idx]
        r1 = rings[r_idx + 1]
        for i in range(k):
            j = (i + 1) % k
            u0, v0 = r0[i], r0[j]
            u1, v1 = r1[i], r1[j]
            added_tris.append(np.array([v0, u0, u1]))
            added_tris.append(np.array([v0, u1, v1]))

    # Flat port cap at s = 0 (rings[-1]): top boundary has directed edge (u1 -> v1) on side quad,
    # so cap fan uses (port_pt, v1, u1) -> check outward alignment with +n.
    top_ring = rings[-1]
    cap_center = port_pt.copy()
    # Snap cap_center exactly onto the port plane of top_ring
    top_plane_d = float(np.mean(np.dot(top_ring, n)))
    cap_center = cap_center + (top_plane_d - float(np.dot(cap_center, n))) * n

    for i in range(k):
        j = (i + 1) % k
        added_tris.append(np.array([cap_center, top_ring[j], top_ring[i]]))

    return np.vstack([clipped, np.array(added_tris, dtype=np.float64)])


def _signed_volume_mm3(tris_mm: np.ndarray) -> float:
    a, b, c = tris_mm[:, 0], tris_mm[:, 1], tris_mm[:, 2]
    return float(np.sum(np.einsum("ij,ij->i", a, np.cross(b, c))) / 6.0)


def run_cleanup(params: dict[str, Any]) -> dict[str, Any]:
    import FreeCAD
    import Mesh
    import MeshPart
    import Part

    if not params.get("input_path"):
        raise ValueError(
            "input_path is required (set it via VCFD_PARAMS, VCFD_PARAMS_JSON, or --input)."
        )
    if not params.get("out_dir"):
        raise ValueError(
            "out_dir is required (set it via VCFD_PARAMS, VCFD_PARAMS_JSON, or --out-dir)."
        )
    in_path = Path(params["input_path"]).resolve()
    if not in_path.exists():
        raise FileNotFoundError(f"Input file not found: {in_path}")

    in_units = str(params["input_units"])
    scale_to_m = unit_scale_to_m(in_units)
    scale_to_mm = scale_to_m * 1000.0

    out_dir = Path(params["out_dir"]).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    basename = str(params["basename"])

    classification = params.get("classification")
    if classification is None:
        if "vcfd-cad-library" in str(in_path) or "/internal/" in str(out_dir):
            classification = "internal"
        else:
            classification = "public"

    ext = in_path.suffix.lower()
    is_step_input = ext in (".step", ".stp")
    lin_defl_m = float(params["linear_deflection_m"])
    ang_defl_deg = float(params["angular_deflection_deg"])

    if is_step_input:
        shape_mm = Part.read(str(in_path))
        mesh_in = MeshPart.meshFromShape(
            Shape=shape_mm,
            LinearDeflection=lin_defl_m * 1000.0,
            AngularDeflection=math.radians(ang_defl_deg),
            Relative=False,
        )
        tris_in_mm = np.array(
            [[[p[0], p[1], p[2]] for p in f.Points] for f in mesh_in.Facets],
            dtype=np.float64,
        )
        vol_before_mm3 = float(shape_mm.Volume)
    elif ext == ".stl":
        mesh_in = Mesh.Mesh(str(in_path))
        tris_in_mm = (
            np.array(
                [[[p[0], p[1], p[2]] for p in f.Points] for f in mesh_in.Facets],
                dtype=np.float64,
            )
            * scale_to_mm
        )
        vol_before_mm3 = _signed_volume_mm3(tris_in_mm)
        shape_mm = None
    else:
        raise ValueError(f"Unsupported input format {ext!r}. Use .stl, .step, or .stp.")

    # Locate ports (explicit or auto-detected)
    user_ports = params.get("ports")
    if user_ports:
        ports_mm = []
        for idx, up in enumerate(user_ports):
            pt = np.asarray(up["point"], dtype=np.float64) * scale_to_mm
            nv = np.asarray(up["normal"], dtype=np.float64)
            nv = nv / np.linalg.norm(nv)
            ports_mm.append(
                {
                    "name": up.get("name", "inlet" if idx == 0 else "outlet"),
                    "point_mm": pt,
                    "normal": nv,
                    "r_eq_mm": float(up.get("radius", 0.0)) * scale_to_mm,
                }
            )
        port_detection_mode = "explicit"
    else:
        ports_mm = detect_ports_from_tris(
            tris_in_mm, swap_ports=bool(params.get("swap_ports", False))
        )
        port_detection_mode = "auto_largest_planar_faces"

    # Optional thread-zone length override(s)
    tz_param = params.get("thread_zone_length")
    tz_list: list[float | None]
    if tz_param is None:
        tz_list = [None] * len(ports_mm)
    elif isinstance(tz_param, list):
        tz_list = [float(x) * scale_to_mm if x is not None else None for x in tz_param]
    else:
        tz_list = [float(tz_param) * scale_to_mm] * len(ports_mm)

    leg_analyses = [
        analyze_port_leg(tris_in_mm, port, thread_zone_mm=tz) for port, tz in zip(ports_mm, tz_list)
    ]

    # Cut & reconstruct straight plain-bore cylinders
    if is_step_input and shape_mm is not None:
        clean_shape_mm = shape_mm.copy()
        for leg in leg_analyses:
            cut_pt = leg["cut_plane_point_mm"]
            n = leg["outward_normal"]
            s_cut = leg["cut_station_s_mm"]
            r_bore = leg["measured_radius_mm"]
            # Cut off half-space s < s_cut using a large cylinder/box
            cut_cyl = Part.makeCylinder(
                r_bore * 3.0,
                s_cut + r_bore * 2.0,
                FreeCAD.Vector(*cut_pt),
                FreeCAD.Vector(*n),
            )
            clean_shape_mm = clean_shape_mm.cut(cut_cyl)
            # Overlap slightly inboard of cut_pt so OCCT boolean fuse produces a single solid
            # with no internal coplanar face at the joint
            overlap = min(0.5, 0.25 * s_cut)
            ext_start = cut_pt - overlap * n
            ext_cyl = Part.makeCylinder(
                r_bore,
                s_cut + overlap,
                FreeCAD.Vector(*ext_start),
                FreeCAD.Vector(*n),
            )
            clean_shape_mm = clean_shape_mm.fuse(ext_cyl, 0.01)
        try:
            clean_shape_mm = clean_shape_mm.removeSplitter()
        except Exception:
            pass
        if len(clean_shape_mm.Solids) == 1:
            clean_shape_mm = clean_shape_mm.Solids[0]
        mesh_clean_mm = MeshPart.meshFromShape(
            Shape=clean_shape_mm,
            LinearDeflection=lin_defl_m * 1000.0,
            AngularDeflection=math.radians(ang_defl_deg),
            Relative=False,
        )
        tris_clean_mm = np.array(
            [[[p[0], p[1], p[2]] for p in f.Points] for f in mesh_clean_mm.Facets],
            dtype=np.float64,
        )
        solid_mm = clean_shape_mm
    else:
        tris_clean_mm = tris_in_mm
        for leg in leg_analyses:
            tris_clean_mm = _extend_cut_port_mesh(
                tris_clean_mm,
                leg,
                axial_rings=int(params.get("axial_rings", 4)),
            )
        # Convert clean watertight mesh to FreeCAD BRep Solid for STEP export
        fc_facets = [
            (
                (float(t[0, 0]), float(t[0, 1]), float(t[0, 2])),
                (float(t[1, 0]), float(t[1, 1]), float(t[1, 2])),
                (float(t[2, 0]), float(t[2, 1]), float(t[2, 2])),
            )
            for t in tris_clean_mm
        ]
        clean_mesh = Mesh.Mesh(fc_facets)
        brep_shell = Part.Shape()
        brep_shell.makeShapeFromMesh(clean_mesh.Topology, 0.01)
        solid_mm = Part.makeSolid(brep_shell)

    # Export STEP in SI meters
    step_path = out_dir / f"{basename}.step"
    step_info = export_step_meters(solid_mm, step_path)

    # Scale clean triangles explicitly to SI meters
    tris_clean_m = tris_clean_mm * 1e-3

    ports_m = [
        {
            "name": leg["name"],
            "point": (leg["port_plane_point_mm"] * 1e-3).tolist(),
            "normal": leg["outward_normal"].tolist(),
            "radius_m": leg["measured_radius_m"],
        }
        for leg in leg_analyses
    ]

    patches = split_mesh_by_port_planes(tris_clean_m, ports_m, dist_tol_m=1e-4, normal_cos_min=0.98)

    inlet_path = out_dir / "inlet.stl"
    outlet_path = out_dir / "outlet.stl"
    walls_path = out_dir / "walls.stl"
    combined_path = out_dir / f"{basename}_combined.stl"

    write_ascii_stl(inlet_path, "inlet", patches["inlet"])
    write_ascii_stl(outlet_path, "outlet", patches["outlet"])
    write_ascii_stl(walls_path, "walls", patches["walls"])
    write_combined_ascii_stl(combined_path, patches)

    checks = check_patches(patches, ports_m)

    vol_before_m3 = vol_before_mm3 * 1e-9
    vol_after_m3 = checks["volume_m3"]
    vol_change_m3 = vol_after_m3 - vol_before_m3
    vol_change_pct = (vol_change_m3 / vol_before_m3 * 100.0) if vol_before_m3 != 0 else 0.0

    # Format JSON-serializable leg summaries
    leg_report = {}
    for leg in leg_analyses:
        leg_report[leg["name"]] = {
            "port_plane_point_m": [round(float(x) * 1e-3, 8) for x in leg["port_plane_point_mm"]],
            "outward_normal": [round(float(x), 6) for x in leg["outward_normal"]],
            "port_equivalent_radius_before_mm": round(leg["port_r_eq_before_mm"], 5),
            "measured_plain_bore_radius_mm": round(leg["measured_radius_mm"], 5),
            "measured_plain_bore_radius_m": round(leg["measured_radius_m"], 8),
            "radius_measurement_source": leg["radius_measurement_source"],
            "radius_fit_std_mm": round(leg["radius_fit_std_mm"], 6),
            "thread_zone_end_s_mm": round(leg["thread_zone_end_mm"], 4),
            "cut_station_s_mm": round(leg["cut_station_s_mm"], 4),
            "cut_station_s_m": round(leg["cut_station_s_mm"] * 1e-3, 7),
            "cut_plane_point_m": [round(float(x) * 1e-3, 8) for x in leg["cut_plane_point_mm"]],
        }

    report = {
        "classification": classification,
        "internal_only_notice": (
            "INTERNAL ONLY - Derived from vendor CAD. Must never be published to git repos or public pages."
            if classification == "internal"
            else None
        ),
        "units": "m (SI)",
        "provenance": {
            "script": str(Path(__file__).resolve()),
            "timestamp_utc": dt.datetime.now(dt.UTC).isoformat(),
            "freecad_version": get_freecad_version(),
            "input_file": str(in_path),
            "input_units": in_units,
            "explicit_scale_to_m": scale_to_m,
            "port_detection_mode": port_detection_mode,
            "port_role_convention": (
                "Auto-assigned deterministically by port centroid (lower Z = inlet, higher Z = outlet)"
                if port_detection_mode != "explicit"
                else "User-supplied"
            ),
            "input_parameters": params,
            "export_settings": {
                "stl_format": "ASCII",
                "stl_units": "m",
                "axial_rings": int(params.get("axial_rings", 4)),
                "step_export": step_info,
            },
        },
        "cleanup_summary": {
            "volume_before_m3": vol_before_m3,
            "volume_before_cm3": vol_before_m3 * 1e6,
            "volume_after_m3": vol_after_m3,
            "volume_after_cm3": vol_after_m3 * 1e6,
            "volume_change_m3": vol_change_m3,
            "volume_change_cm3": vol_change_m3 * 1e6,
            "volume_change_pct": vol_change_pct,
            "legs": leg_report,
        },
        "outputs": {
            "step": str(step_path),
            "inlet_stl": str(inlet_path),
            "outlet_stl": str(outlet_path),
            "walls_stl": str(walls_path),
            "combined_stl": str(combined_path),
        },
        "checks": checks,
    }

    report_path = out_dir / f"{basename}_report.json"
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    if classification == "internal":
        (out_dir / "INTERNAL_ONLY.txt").write_text(
            "INTERNAL ONLY - Vendor-derived CAD geometry.\n"
            f"Source: {in_path}\n"
            "Do NOT commit to gpu7/vCFD or publish externally.\n",
            encoding="utf-8",
        )

    print(f"Wrote plain-bore cleanup outputs to {out_dir}")
    print(
        f"  vol_before={vol_before_m3 * 1e6:.4f} cm3 -> vol_after={vol_after_m3 * 1e6:.4f} cm3 "
        f"({vol_change_pct:+.3f}%), facets={checks['patch_facet_counts']}, "
        f"all_checks_passed={checks['all_checks_passed']}"
    )
    return report


def main() -> None:
    params = load_params(DEFAULT_PARAMS, __file__, build_cli_parser)
    run_cleanup(params)


if __name__ == "__main__" or (
    in_freecad() and any(Path(a).name == Path(__file__).name for a in sys.argv)
):
    main()
