"""Shared utilities for vCFD Job 1 FreeCAD scripts.

Provides:
- Parameter loading compatible with headless `freecadcmd` (env vars
  VCFD_PARAMS_JSON / VCFD_PARAMS, plus transparent CLI wrapper when
  invoked via `python3`).
- SI-meter STEP export and named ASCII STL / combined multi-solid ASCII STL export.
- Pure-NumPy topological and geometric checks (watertightness, closed shell,
  shell count, outward normals, signed volume, bounding box, port planarity).
"""

from __future__ import annotations

import json
import math
import os
import subprocess
import sys
from collections import defaultdict, deque
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

UNIT_TO_M: dict[str, float] = {
    "m": 1.0,
    "meter": 1.0,
    "meters": 1.0,
    "metre": 1.0,
    "metres": 1.0,
    "mm": 1e-3,
    "millimeter": 1e-3,
    "millimeters": 1e-3,
    "in": 0.0254,
    "inch": 0.0254,
    "inches": 0.0254,
}


def unit_scale_to_m(unit_name: str) -> float:
    key = unit_name.strip().lower()
    if key not in UNIT_TO_M:
        raise ValueError(f"Unsupported unit {unit_name!r}. Supported: m, mm, in.")
    return UNIT_TO_M[key]


def in_freecad() -> bool:
    try:
        import FreeCAD  # noqa: F401

        return True
    except ImportError:
        return False


def get_freecad_version() -> str:
    import FreeCAD

    v = FreeCAD.Version()
    # e.g. ['1', '0', '0', '', ..., '2026/08/25 11:49:11']
    major, minor, patch = v[0], v[1], v[2]
    rev = v[3] if len(v) > 3 and v[3] else ""
    build_date = v[5] if len(v) > 5 and v[5] else ""
    ver = f"{major}.{minor}.{patch}"
    if rev:
        ver += f" (rev {rev})"
    if build_date:
        ver += f" [{build_date}]"
    return ver


def load_params(
    defaults: dict[str, Any],
    script_path: str,
    build_parser: Callable[[], Any] | None = None,
) -> dict[str, Any]:
    """Load parameters for a FreeCAD script.

    Supports three invocation modes:
    1. `VCFD_PARAMS_JSON=/path/to/file.json freecadcmd script.py`
    2. `VCFD_PARAMS='{"key": "val"}' freecadcmd script.py`
    3. `python3 script.py --flag val ...` (parses CLI flags and re-execs
       under `freecadcmd` with VCFD_PARAMS set).
    """
    if not in_freecad():
        if build_parser is None:
            raise RuntimeError("This script must be run with freecadcmd.")
        parser = build_parser()
        args = parser.parse_args()
        cli_params = {k: v for k, v in vars(args).items() if v is not None}
        env = os.environ.copy()
        env["VCFD_PARAMS"] = json.dumps(cli_params)
        cmd = ["freecadcmd", str(Path(script_path).resolve())]
        proc = subprocess.run(cmd, env=env)
        sys.exit(proc.returncode)

    params = dict(defaults)
    json_file = os.environ.get("VCFD_PARAMS_JSON")
    if json_file:
        with open(json_file, encoding="utf-8") as fh:
            loaded = json.load(fh)
        if not isinstance(loaded, dict):
            raise ValueError("VCFD_PARAMS_JSON must contain a JSON object.")
        params.update({k: v for k, v in loaded.items() if v is not None})

    inline = os.environ.get("VCFD_PARAMS")
    if inline:
        loaded = json.loads(inline)
        if not isinstance(loaded, dict):
            raise ValueError("VCFD_PARAMS must be a JSON object.")
        params.update({k: v for k, v in loaded.items() if v is not None})

    return params


def export_step_meters(solid_mm: Any, step_path: Path) -> dict[str, Any]:
    """Export a FreeCAD Part.Shape (built in mm) to STEP in SI meters.

    FreeCAD's OCCT kernel uses mm internally. We set the STEP export unit to
    meters (M) via Part.exportUnits / preferences so the exported STEP file
    uses SI_UNIT($,.METRE.) with coordinates in meters.
    """
    import FreeCAD
    import Part

    step_path = Path(step_path)
    step_path.parent.mkdir(parents=True, exist_ok=True)

    # Set STEP export unit to meters in FreeCAD 1.0
    unit_mode = "M"
    if hasattr(Part, "exportUnits"):
        Part.exportUnits("M")
    FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Mod/Part/STEP").SetString("Unit", "M")
    FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Mod/Import").SetInt("Unit", 1)

    # Scale coordinates from mm to m so STEP coordinates match SI_UNIT($,.METRE.)
    solid_m = solid_mm.copy()
    solid_m.scale(1e-3)
    solid_m.exportStep(str(step_path))

    # Verify the SI_UNIT line in the written STEP file
    step_unit_found = "unknown"
    with open(step_path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if "SI_UNIT" in line and "METRE" in line:
                step_unit_found = line.strip()
                break

    # Re-read STEP in FreeCAD (which converts SI_UNIT METRE -> internal mm) to verify round-trip volume
    reimported = Part.read(str(step_path))
    reimport_vol_m3 = float(reimported.Volume) * 1e-9

    return {
        "step_path": str(step_path),
        "requested_unit": unit_mode,
        "step_si_unit_line": step_unit_found,
        "is_valid_solid": bool(solid_mm.isValid()),
        "is_closed_solid": bool(solid_mm.isClosed()),
        "brep_volume_m3": float(solid_mm.Volume) * 1e-9,
        "reimport_volume_m3": reimport_vol_m3,
    }


def _triangle_normals(tris: np.ndarray) -> np.ndarray:
    """Return unit normals for (N, 3, 3) triangle array."""
    if len(tris) == 0:
        return np.empty((0, 3), dtype=np.float64)
    e1 = tris[:, 1, :] - tris[:, 0, :]
    e2 = tris[:, 2, :] - tris[:, 0, :]
    cross = np.cross(e1, e2)
    norms = np.linalg.norm(cross, axis=1, keepdims=True)
    safe = np.where(norms > 1e-30, norms, 1.0)
    return cross / safe


def _format_solid_ascii_stl(solid_name: str, tris: np.ndarray) -> list[str]:
    normals = _triangle_normals(tris)
    lines = [f"solid {solid_name}"]
    for i in range(len(tris)):
        n = normals[i]
        a, b, c = tris[i, 0], tris[i, 1], tris[i, 2]
        lines.append(f"  facet normal {n[0]:.9e} {n[1]:.9e} {n[2]:.9e}")
        lines.append("    outer loop")
        lines.append(f"      vertex {a[0]:.9e} {a[1]:.9e} {a[2]:.9e}")
        lines.append(f"      vertex {b[0]:.9e} {b[1]:.9e} {b[2]:.9e}")
        lines.append(f"      vertex {c[0]:.9e} {c[1]:.9e} {c[2]:.9e}")
        lines.append("    endloop")
        lines.append("  endfacet")
    lines.append(f"endsolid {solid_name}")
    return lines


def write_ascii_stl(path: Path, solid_name: str, tris: np.ndarray) -> int:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = _format_solid_ascii_stl(solid_name, tris)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return int(len(tris))


def write_combined_ascii_stl(
    path: Path,
    patches: dict[str, np.ndarray],
    order: tuple[str, ...] = ("inlet", "outlet", "walls"),
) -> int:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    all_lines: list[str] = []
    total = 0
    for name in order:
        tris = patches[name]
        all_lines.extend(_format_solid_ascii_stl(name, tris))
        total += int(len(tris))
    path.write_text("\n".join(all_lines) + "\n", encoding="utf-8")
    return total


def split_mesh_by_port_planes(
    tris_m: np.ndarray,
    ports_m: list[dict[str, Any]],
    dist_tol_m: float = 1e-4,
    normal_cos_min: float = 0.95,
) -> dict[str, np.ndarray]:
    """Split (N, 3, 3) meter-scale triangles into inlet, outlet, and walls.

    Each port dict has: {"name": "inlet"|"outlet", "point": [x,y,z],
    "normal": [nx,ny,nz], optional "radius_m": float}.
    """
    n_tris = len(tris_m)
    normals = _triangle_normals(tris_m)
    centroids = tris_m.mean(axis=1)
    assigned = np.zeros(n_tris, dtype=bool)
    patches: dict[str, np.ndarray] = {}

    for port in ports_m:
        name = port["name"]
        pt = np.asarray(port["point"], dtype=np.float64)
        n_port = np.asarray(port["normal"], dtype=np.float64)
        n_port = n_port / np.linalg.norm(n_port)

        # Signed distance of all 3 vertices from the port plane
        v_dist = np.abs(np.einsum("ijk,k->ij", tris_m - pt, n_port))
        on_plane = np.all(v_dist <= dist_tol_m, axis=1)
        aligned = np.einsum("ij,j->i", normals, n_port) >= normal_cos_min
        mask = (~assigned) & on_plane & aligned

        if "radius_m" in port and port["radius_m"] is not None:
            r_max = 1.25 * float(port["radius_m"])
            rel_c = centroids - pt
            perp = rel_c - np.outer(np.dot(rel_c, n_port), n_port)
            within_r = np.linalg.norm(perp, axis=1) <= r_max
            mask = mask & within_r

        patches[name] = tris_m[mask]
        assigned |= mask

    patches["walls"] = tris_m[~assigned]
    return patches


def check_patches(
    patches: dict[str, np.ndarray],
    ports_m: list[dict[str, Any]],
    quant_decimals: int = 7,
) -> dict[str, Any]:
    """Run topological and geometric checks on meter-scale named STL patches."""
    all_list = [patches[k] for k in ("inlet", "outlet", "walls") if len(patches[k]) > 0]
    all_tris = np.vstack(all_list) if all_list else np.empty((0, 3, 3), dtype=np.float64)
    n_total = len(all_tris)

    # Quantize vertices to 10^(-quant_decimals) m (default 0.1 um)
    scale = 10**quant_decimals
    q = np.rint(all_tris * scale).astype(np.int64)

    undirected_counts: dict[tuple[tuple[int, int, int], tuple[int, int, int]], int] = defaultdict(
        int
    )
    directed_counts: dict[tuple[tuple[int, int, int], tuple[int, int, int]], int] = defaultdict(int)
    edge_to_tris: dict[tuple[tuple[int, int, int], tuple[int, int, int]], list[int]] = defaultdict(
        list
    )

    for ti in range(n_total):
        v0 = (int(q[ti, 0, 0]), int(q[ti, 0, 1]), int(q[ti, 0, 2]))
        v1 = (int(q[ti, 1, 0]), int(q[ti, 1, 1]), int(q[ti, 1, 2]))
        v2 = (int(q[ti, 2, 0]), int(q[ti, 2, 1]), int(q[ti, 2, 2]))
        for u, v in ((v0, v1), (v1, v2), (v2, v0)):
            ukey = (u, v) if u <= v else (v, u)
            undirected_counts[ukey] += 1
            directed_counts[(u, v)] += 1
            edge_to_tris[ukey].append(ti)

    boundary_edges = sum(1 for c in undirected_counts.values() if c == 1)
    non_manifold_edges = sum(1 for c in undirected_counts.values() if c > 2)
    watertight = (n_total > 0) and (boundary_edges == 0) and (non_manifold_edges == 0)

    # Orientation consistency: every directed edge (u, v) must appear once and (v, u) once
    orientation_conflicts = sum(
        1 for (u, v), c in directed_counts.items() if c != 1 or directed_counts.get((v, u), 0) != 1
    )

    # Connected shell count via BFS over shared edges
    visited = np.zeros(n_total, dtype=bool)
    shell_count = 0
    # Build adjacency from edge_to_tris
    adj: list[list[int]] = [[] for _ in range(n_total)]
    for tlist in edge_to_tris.values():
        if len(tlist) >= 2:
            t0 = tlist[0]
            for t1 in tlist[1:]:
                adj[t0].append(t1)
                adj[t1].append(t0)

    for start in range(n_total):
        if visited[start]:
            continue
        shell_count += 1
        dq = deque([start])
        visited[start] = True
        while dq:
            cur = dq.popleft()
            for nb in adj[cur]:
                if not visited[nb]:
                    visited[nb] = True
                    dq.append(nb)

    # Signed volume via divergence theorem: sum(a . (b x c)) / 6
    a = all_tris[:, 0, :]
    b = all_tris[:, 1, :]
    c = all_tris[:, 2, :]
    signed_vol_m3 = float(np.sum(np.einsum("ij,ij->i", a, np.cross(b, c))) / 6.0)

    # Bounding box
    flat_pts = all_tris.reshape(-1, 3)
    bb_min = flat_pts.min(axis=0)
    bb_max = flat_pts.max(axis=0)
    bb_size = bb_max - bb_min

    # Port checks
    port_reports: dict[str, Any] = {}
    ports_ok = True
    for port in ports_m:
        name = port["name"]
        ptris = patches.get(name, np.empty((0, 3, 3), dtype=np.float64))
        p_pt = np.asarray(port["point"], dtype=np.float64)
        p_n = np.asarray(port["normal"], dtype=np.float64)
        p_n = p_n / np.linalg.norm(p_n)

        if len(ptris) == 0:
            ports_ok = False
            port_reports[name] = {
                "facet_count": 0,
                "position_m": p_pt.tolist(),
                "expected_outward_normal": p_n.tolist(),
                "ok": False,
            }
            continue

        e1 = ptris[:, 1, :] - ptris[:, 0, :]
        e2 = ptris[:, 2, :] - ptris[:, 0, :]
        cross = np.cross(e1, e2)
        areas = 0.5 * np.linalg.norm(cross, axis=1)
        total_area = float(areas.sum())
        n_sum = (cross * 0.5).sum(axis=0)
        mean_n = n_sum / np.linalg.norm(n_sum)
        mean_dot = float(np.dot(mean_n, p_n))

        centroids = ptris.mean(axis=1)
        area_centroid = (centroids * areas[:, None]).sum(axis=0) / total_area
        v_plane_err = float(np.max(np.abs(np.einsum("ijk,k->ij", ptris - p_pt, p_n))))
        r_eq = math.sqrt(total_area / math.pi)
        ok = (v_plane_err < 1e-5) and (mean_dot > 0.999)
        if not ok:
            ports_ok = False

        port_reports[name] = {
            "facet_count": int(len(ptris)),
            "position_m": [round(float(x), 8) for x in area_centroid],
            "plane_point_m": [round(float(x), 8) for x in p_pt],
            "outward_normal": [round(float(x), 6) for x in mean_n],
            "area_m2": total_area,
            "equivalent_radius_m": r_eq,
            "planarity_max_error_m": v_plane_err,
            "mean_normal_alignment": mean_dot,
            "flat_and_outward": ok,
        }

    normals_outward = (signed_vol_m3 > 0.0) and (orientation_conflicts == 0) and ports_ok
    all_passed = bool(watertight and (shell_count == 1) and normals_outward and ports_ok)

    return {
        "watertight": watertight,
        "closed_shell": watertight,
        "shell_count": int(shell_count),
        "boundary_edges": int(boundary_edges),
        "non_manifold_edges": int(non_manifold_edges),
        "orientation_conflicts": int(orientation_conflicts),
        "normals_outward": normals_outward,
        "patch_facet_counts": {
            "inlet": int(len(patches.get("inlet", []))),
            "outlet": int(len(patches.get("outlet", []))),
            "walls": int(len(patches.get("walls", []))),
            "total": int(n_total),
        },
        "volume_m3": signed_vol_m3,
        "volume_cm3": signed_vol_m3 * 1e6,
        "bounding_box_m": {
            "min": [round(float(x), 8) for x in bb_min],
            "max": [round(float(x), 8) for x in bb_max],
            "size": [round(float(x), 8) for x in bb_size],
        },
        "ports": port_reports,
        "all_checks_passed": all_passed,
    }
