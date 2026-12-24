"""Headless FreeCADCmd geometry generator.

Run with FreeCAD's interpreter, not the project venv:

    FreeCADCmd src/vcfd/cad/freecad_generate.py

Parameters are read from the JSON file named by VCFD_CAD_PARAMS.
FreeCAD stores lengths in millimetres. STL vertices are scaled to metres
once, by multiplying by 0.001.
"""

from __future__ import annotations

import json
import math
import os
import sys
from pathlib import Path

MM_PER_M = 1000.0
M_PER_MM = 0.001
VOLUME_MM3_TO_M3 = 1.0e-9


def _params_path() -> Path:
    raw = os.environ.get("VCFD_CAD_PARAMS", "").strip()
    if not raw:
        raise SystemExit("VCFD_CAD_PARAMS is not set.")
    path = Path(raw)
    if not path.is_file():
        raise SystemExit(f"CAD params file not found: {path}")
    return path


def _load_params() -> dict:
    return json.loads(_params_path().read_text(encoding="utf-8"))


def _classify_pipe_faces(shape, length_mm: float):
    tol = max(1.0e-3, 1.0e-6 * abs(length_mm))
    inlet = []
    outlet = []
    walls = []
    for face in shape.Faces:
        com = face.CenterOfMass
        surface_id = getattr(face.Surface, "TypeId", "")
        is_plane = "Plane" in surface_id
        if is_plane and abs(com.x) <= tol:
            inlet.append(face)
        elif is_plane and abs(com.x - length_mm) <= tol:
            outlet.append(face)
        else:
            walls.append(face)
    if not inlet or not outlet or not walls:
        raise RuntimeError(
            "Could not classify pipe faces into inlet (x≈0), outlet (x≈length), and walls."
        )
    return {"inlet": inlet, "outlet": outlet, "walls": walls}


def _tessellate_face(face, linear_mm: float, angular_deg: float):
    angular_rad = math.radians(angular_deg)
    try:
        import MeshPart

        mesh = MeshPart.meshFromShape(
            Shape=face,
            LinearDeflection=linear_mm,
            AngularDeflection=angular_rad,
            Relative=False,
        )
        points = [(p.x, p.y, p.z) for p in mesh.Topology[0]]
        facets = list(mesh.Topology[1])
        triangles = []
        for i, j, k in facets:
            triangles.append((points[i], points[j], points[k]))
        return triangles
    except Exception:
        points, facets = face.tessellate(linear_mm)
        triangles = []
        for i, j, k in facets:
            a, b, c = points[i], points[j], points[k]
            triangles.append(((a.x, a.y, a.z), (b.x, b.y, b.z), (c.x, c.y, c.z)))
        return triangles


def _scale_triangles(triangles, factor: float):
    scaled = []
    for tri in triangles:
        scaled.append(tuple((p[0] * factor, p[1] * factor, p[2] * factor) for p in tri))
    return scaled


def _normal(tri):
    (ax, ay, az), (bx, by, bz), (cx, cy, cz) = tri
    ux, uy, uz = bx - ax, by - ay, bz - az
    vx, vy, vz = cx - ax, cy - ay, cz - az
    nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
    mag = math.sqrt(nx * nx + ny * ny + nz * nz)
    if mag == 0.0:
        return (0.0, 0.0, 0.0)
    return (nx / mag, ny / mag, nz / mag)


def _write_ascii_stl(path: Path, solid_name: str, triangles) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"solid {solid_name}"]
    for tri in triangles:
        nx, ny, nz = _normal(tri)
        lines.append(f"  facet normal {nx:.9g} {ny:.9g} {nz:.9g}")
        lines.append("    outer loop")
        for x, y, z in tri:
            lines.append(f"      vertex {x:.9g} {y:.9g} {z:.9g}")
        lines.append("    endloop")
        lines.append("  endfacet")
    lines.append(f"endsolid {solid_name}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return len(triangles)


def _bbox(triangles_by_patch) -> dict[str, float]:
    xs, ys, zs = [], [], []
    for triangles in triangles_by_patch.values():
        for tri in triangles:
            for x, y, z in tri:
                xs.append(x)
                ys.append(y)
                zs.append(z)
    return {
        "xmin": min(xs),
        "xmax": max(xs),
        "ymin": min(ys),
        "ymax": max(ys),
        "zmin": min(zs),
        "zmax": max(zs),
    }


def _build_pipe(radius_mm: float, length_mm: float):
    import FreeCAD as App
    import Part

    doc = App.newDocument("vcfd_pipe")
    cyl = doc.addObject("Part::Cylinder", "FluidPipe")
    cyl.Radius = radius_mm
    cyl.Height = length_mm
    cyl.Angle = 360.0
    # Part::Cylinder is along +Z. Rotate 90 deg about +Y so the pipe runs +X.
    cyl.Placement = App.Placement(
        App.Vector(0.0, 0.0, 0.0),
        App.Rotation(App.Vector(0.0, 1.0, 0.0), 90.0),
    )
    doc.recompute()
    shape = cyl.Shape.copy()
    if shape.isNull() or not shape.Faces:
        # Fallback if the parametric object did not produce a solid.
        shape = Part.makeCylinder(radius_mm, length_mm)
        shape.rotate(App.Vector(0.0, 0.0, 0.0), App.Vector(0.0, 1.0, 0.0), 90.0)
        feat = doc.addObject("Part::Feature", "FluidPipeSolid")
        feat.Shape = shape
        doc.recompute()
        shape = feat.Shape
    return doc, shape


def _export_step(shape, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        shape.exportStep(str(path))
    except Exception:
        import Import

        Import.export([shape], str(path))


def generate_pipe(params: dict) -> dict:
    case_dir = Path(params["case_dir"]).resolve()
    name = params["geometry_name"]
    radius_m = float(params["radius_m"])
    length_m = float(params["length_m"])
    linear_mm = float(params["linear_deflection_mm"])
    angular_deg = float(params["angular_deflection_deg"])
    radius_mm = radius_m * MM_PER_M
    length_mm = length_m * MM_PER_M

    cad_dir = case_dir / "cad"
    tri_dir = case_dir / "constant" / "triSurface"
    cad_dir.mkdir(parents=True, exist_ok=True)
    tri_dir.mkdir(parents=True, exist_ok=True)

    doc, shape = _build_pipe(radius_mm, length_mm)
    fcstd = cad_dir / f"{name}.FCStd"
    step = cad_dir / f"{name}.step"
    doc.saveAs(str(fcstd))
    _export_step(shape, step)

    classified = _classify_pipe_faces(shape, length_mm)
    scaled_patches = {}
    stl_paths = {}
    triangle_counts = {}
    for patch, faces in classified.items():
        triangles_mm = []
        for face in faces:
            triangles_mm.extend(_tessellate_face(face, linear_mm, angular_deg))
        triangles_m = _scale_triangles(triangles_mm, M_PER_MM)
        stl_path = tri_dir / f"{patch}.stl"
        triangle_counts[patch] = _write_ascii_stl(stl_path, patch, triangles_m)
        stl_paths[patch] = str(stl_path)
        scaled_patches[patch] = triangles_m

    volume_m3 = float(shape.Volume) * VOLUME_MM3_TO_M3
    meta = {
        "shape": "pipe",
        "geometry_name": name,
        "radius_m": radius_m,
        "length_m": length_m,
        "linear_deflection_mm": linear_mm,
        "angular_deflection_deg": angular_deg,
        "axis": "+X",
        "units": "m",
        "mock": False,
        "fcstd_path": str(fcstd),
        "step_path": str(step),
        "stl_paths": stl_paths,
        "patches": ["inlet", "outlet", "walls"],
        "triangle_counts": triangle_counts,
        "bounding_box_m": _bbox(scaled_patches),
        "volume_m3": volume_m3,
    }
    meta_path = cad_dir / f"{name}.json"
    meta_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    meta["metadata_path"] = str(meta_path)
    print("VCFD_CAD_JSON:" + json.dumps(meta), flush=True)
    return meta


def main() -> int:
    params = _load_params()
    shape = str(params.get("shape", "pipe")).strip().lower()
    builders = {"pipe": generate_pipe}
    builder = builders.get(shape)
    if builder is None:
        raise SystemExit(f"Unsupported shape '{shape}'.")
    builder(params)
    return 0


if __name__ == "__main__":
    sys.exit(main())
