"""ASCII STL helpers for named OpenFOAM surface patches."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from pathlib import Path

Point = tuple[float, float, float]
Triangle = tuple[Point, Point, Point]


def _sub(a: Point, b: Point) -> Point:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(a: Point, b: Point) -> Point:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _norm(v: Point) -> Point:
    mag = (v[0] ** 2 + v[1] ** 2 + v[2] ** 2) ** 0.5
    if mag == 0.0:
        return (0.0, 0.0, 0.0)
    return (v[0] / mag, v[1] / mag, v[2] / mag)


def triangle_normal(tri: Triangle) -> Point:
    a, b, c = tri
    return _norm(_cross(_sub(b, a), _sub(c, a)))


def write_ascii_stl(path: Path, solid_name: str, triangles: Sequence[Triangle]) -> int:
    """Write an ASCII STL. Returns the triangle count."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"solid {solid_name}"]
    for tri in triangles:
        nx, ny, nz = triangle_normal(tri)
        lines.append(f"  facet normal {nx:.9g} {ny:.9g} {nz:.9g}")
        lines.append("    outer loop")
        for x, y, z in tri:
            lines.append(f"      vertex {x:.9g} {y:.9g} {z:.9g}")
        lines.append("    endloop")
        lines.append("  endfacet")
    lines.append(f"endsolid {solid_name}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return len(triangles)


def read_ascii_stl_vertices(path: Path) -> list[Point]:
    vertices: list[Point] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        parts = raw.split()
        if len(parts) == 4 and parts[0] == "vertex":
            vertices.append((float(parts[1]), float(parts[2]), float(parts[3])))
    return vertices


def bounding_box_m(points: Iterable[Point]) -> dict[str, float]:
    xs: list[float] = []
    ys: list[float] = []
    zs: list[float] = []
    for x, y, z in points:
        xs.append(x)
        ys.append(y)
        zs.append(z)
    if not xs:
        raise ValueError("Cannot compute a bounding box from an empty point set.")
    return {
        "xmin": min(xs),
        "xmax": max(xs),
        "ymin": min(ys),
        "ymax": max(ys),
        "zmin": min(zs),
        "zmax": max(zs),
    }


def scale_triangles(triangles: Sequence[Triangle], factor: float) -> list[Triangle]:
    scaled: list[Triangle] = []
    for tri in triangles:
        a, b, c = tri
        scaled.append(
            (
                (a[0] * factor, a[1] * factor, a[2] * factor),
                (b[0] * factor, b[1] * factor, b[2] * factor),
                (c[0] * factor, c[1] * factor, c[2] * factor),
            )
        )
    return scaled
