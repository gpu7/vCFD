"""blockMesh writers for the aeroacoustic templates.

Cylinder cases scale the committed polar O-grid. Tandem and side-mirror cases
rebuild the same coarse topologies with lengths measured in diameters.
"""

from __future__ import annotations

import math
import re

_COMPONENT = r"[+-]?(?:\d+\.\d+(?:[eE][+-]?\d+)?|\d+[eE][+-]?\d+)"
_TRIPLE = re.compile(rf"\(({_COMPONENT})\s+({_COMPONENT})\s+({_COMPONENT})\)")
_HEX_COUNTS = re.compile(r"(hex \([^)]+\) \()(\d+) (\d+) 1(\))")

SPAN = 0.01


def fmt(value: float) -> str:
    return f"{value:.8f}"


def scale_cylinder_blockmesh(text: str, scale: float, *, fine: bool) -> str:
    """Scale a cylinder blockMeshDict in x and y. Optionally double the cell counts."""
    if scale <= 0:
        raise ValueError("Mesh scale must be positive.")

    def _point(match: re.Match[str]) -> str:
        x = float(match.group(1)) * scale
        y = float(match.group(2)) * scale
        z = match.group(3)
        return f"({fmt(x)} {fmt(y)} {z})"

    scaled = _TRIPLE.sub(_point, text)
    if not fine:
        return scaled

    def _counts(match: re.Match[str]) -> str:
        radial = int(match.group(2)) * 2
        tangential = int(match.group(3)) * 2
        return f"{match.group(1)}{radial} {tangential} 1{match.group(4)}"

    return _HEX_COUNTS.sub(_counts, scaled)


def write_tandem_blockmesh(diameter: float, spacing: float, *, fine: bool) -> str:
    """Two-cylinder O-grids. Reference coarse mesh is 1248 cells at D=0.1, spacing=0.4."""
    if diameter <= 0 or spacing <= 0:
        raise ValueError("Diameter and spacing must be positive.")
    radius = 0.5 * diameter
    half = 1.2 * diameter
    if spacing <= 2.0 * half:
        raise ValueError("Tandem spacing must leave a gap between the two O-grids.")
    mult = 2 if fine else 1
    n_th = 4 * mult
    n_r = 8 * mult
    n_far = 8 * mult
    gap = spacing - 2.0 * half
    ref_gap = 1.6 * diameter
    n_gap = max(2 * mult, round((4 * mult) * gap / ref_gap))
    x_lines = [
        -8.0 * diameter,
        -half,
        0.0,
        half,
        spacing - half,
        spacing,
        spacing + half,
        spacing + 8.0 * diameter,
    ]
    y_lines = [-8.0 * diameter, -half, 0.0, half, 8.0 * diameter]
    n_x = [n_far, n_th, n_th, n_gap, n_th, n_th, n_far]
    n_y = [n_far, n_th, n_th, n_far]
    ogrid = {(1, 1), (2, 1), (1, 2), (2, 2), (4, 1), (5, 1), (4, 2), (5, 2)}
    skip = {(2, 2), (5, 2)}
    centers = [(0.0, 0.0), (spacing, 0.0)]
    outer = [
        [(3, 2), (3, 3), (2, 3), (1, 3), (1, 2), (1, 1), (2, 1), (3, 1)],
        [(6, 2), (6, 3), (5, 3), (4, 3), (4, 2), (4, 1), (5, 1), (6, 1)],
    ]
    return _two_cylinder_mesh(
        x_lines=x_lines,
        y_lines=y_lines,
        n_x=n_x,
        n_y=n_y,
        ogrid=ogrid,
        skip=skip,
        centers=centers,
        outer=outer,
        radius=radius,
        n_r=n_r,
        n_th=n_th,
        header=[
            "// Two circular cylinders in tandem. Coarse 2D mesh.",
            "//",
            f"// D = {fmt(diameter)} m, centers (0, 0) and ({fmt(spacing)}, 0).",
            "// Each wall is an 8-block O-grid. The solid interiors are not meshed.",
        ],
    )


def write_side_mirror_blockmesh(diameter: float, *, fine: bool) -> str:
    """Semicircular housing on a plate. Reference coarse mesh is 568 cells at D=0.1."""
    if diameter <= 0:
        raise ValueError("Diameter must be positive.")
    radius = 0.5 * diameter
    half = 1.2 * diameter
    mult = 2 if fine else 1
    n_th = 6 * mult
    n_r = 8 * mult
    x_lines = [-8.0 * diameter, -half, 0.0, half, 12.0 * diameter]
    y_lines = [0.0, half, 8.0 * diameter]
    n_x = [8 * mult, n_th, n_th, 12 * mult]
    n_y = [n_th, 8 * mult]
    ogrid = {(1, 0), (2, 0)}
    skip = {(2, 0)}
    cart, verts = _cartesian(x_lines, y_lines, skip)
    inner = _arc_points(verts, (0.0, 0.0), radius, 5)
    blocks: list[dict] = []
    for k in range(4):
        ox, oy = _mirror_outer(k)
        nx, ny = _mirror_outer(k + 1)
        blocks.append(
            _block(
                [
                    inner[k][0],
                    cart[(ox, oy, 0)],
                    cart[(nx, ny, 0)],
                    inner[k + 1][0],
                    inner[k][1],
                    cart[(ox, oy, 1)],
                    cart[(nx, ny, 1)],
                    inner[k + 1][1],
                ],
                (n_r, n_th, 1),
                (8, 1, 1),
            )
        )
    _add_cartesian_blocks(blocks, cart, n_x, n_y, ogrid)
    inlet, outlet, top, plate = _mirror_outer_patches(cart, n_x, n_y, inner)
    mirror = [
        [inner[k][0], inner[k][1], inner[k + 1][1], inner[k + 1][0]] for k in range(4)
    ]
    front, back = _span_faces(blocks)
    edges = _arc_edges(inner, (0.0, 0.0), radius, 4)
    boundary = {
        "inlet": inlet,
        "outlet": outlet,
        "top": top,
        "plate": plate,
        "mirror": mirror,
        "front": front,
        "back": back,
    }
    kinds = {
        "inlet": "patch",
        "outlet": "patch",
        "top": "symmetry",
        "plate": "wall",
        "mirror": "wall",
        "front": "empty",
        "back": "empty",
    }
    header = [
        "// Side-mirror housing: semicircle on a flat plate. Coarse 2D mesh.",
        "//",
        f"// D = {fmt(diameter)} m, center (0, 0) on the plate.",
        "// The solid interior is not meshed.",
    ]
    return _render(verts, blocks, edges, boundary, kinds, header)


def _mirror_outer(index: int) -> tuple[int, int]:
    nodes = [(3, 0), (3, 1), (2, 1), (1, 1), (1, 0)]
    return nodes[index]


def _two_cylinder_mesh(
    *,
    x_lines: list[float],
    y_lines: list[float],
    n_x: list[int],
    n_y: list[int],
    ogrid: set[tuple[int, int]],
    skip: set[tuple[int, int]],
    centers: list[tuple[float, float]],
    outer: list[list[tuple[int, int]]],
    radius: float,
    n_r: int,
    n_th: int,
    header: list[str],
) -> str:
    cart, verts = _cartesian(x_lines, y_lines, skip)
    inner = [_arc_points(verts, center, radius, 8) for center in centers]
    blocks: list[dict] = []
    for c, _center in enumerate(centers):
        for k in range(8):
            nxt = (k + 1) % 8
            ox, oy = outer[c][k]
            nx, ny = outer[c][nxt]
            blocks.append(
                _block(
                    [
                        inner[c][k][0],
                        cart[(ox, oy, 0)],
                        cart[(nx, ny, 0)],
                        inner[c][nxt][0],
                        inner[c][k][1],
                        cart[(ox, oy, 1)],
                        cart[(nx, ny, 1)],
                        inner[c][nxt][1],
                    ],
                    (n_r, n_th, 1),
                    (8, 1, 1),
                )
            )
    _add_cartesian_blocks(blocks, cart, n_x, n_y, ogrid)
    inlet, outlet, bottom, top, walls = _tandem_patches(cart, n_x, n_y, inner)
    front, back = _span_faces(blocks)
    edges: list[tuple[int, int, float, float, float]] = []
    for c, center in enumerate(centers):
        edges.extend(_arc_edges(inner[c], center, radius, 8))
    boundary = {
        "inlet": inlet,
        "outlet": outlet,
        "bottom": bottom,
        "top": top,
        "upstreamCylinder": walls[0],
        "downstreamCylinder": walls[1],
        "front": front,
        "back": back,
    }
    kinds = {
        "inlet": "patch",
        "outlet": "patch",
        "bottom": "symmetry",
        "top": "symmetry",
        "upstreamCylinder": "wall",
        "downstreamCylinder": "wall",
        "front": "empty",
        "back": "empty",
    }
    return _render(verts, blocks, edges, boundary, kinds, header)


def _cartesian(
    x_lines: list[float],
    y_lines: list[float],
    skip: set[tuple[int, int]],
) -> tuple[dict[tuple[int, int, int], int], list[tuple[float, float, float]]]:
    cart: dict[tuple[int, int, int], int] = {}
    verts: list[tuple[float, float, float]] = []
    for iz, z in enumerate((0.0, SPAN)):
        for iy, y in enumerate(y_lines):
            for ix, x in enumerate(x_lines):
                if (ix, iy) in skip:
                    continue
                cart[(ix, iy, iz)] = len(verts)
                verts.append((x, y, z))
    return cart, verts


def _arc_points(
    verts: list[tuple[float, float, float]],
    center: tuple[float, float],
    radius: float,
    count: int,
) -> list[list[int]]:
    cx, cy = center
    ring: list[list[int]] = []
    for k in range(count):
        theta = math.radians(45 * k)
        if k % 2 == 0:
            cosine = float(round(math.cos(theta)))
            sine = float(round(math.sin(theta)))
        else:
            cosine = math.cos(theta)
            sine = math.sin(theta)
        ids = []
        for z in (0.0, SPAN):
            ids.append(len(verts))
            verts.append((cx + radius * cosine, cy + radius * sine, z))
        ring.append(ids)
    return ring


def _arc_edges(
    inner: list[list[int]],
    center: tuple[float, float],
    radius: float,
    sectors: int,
) -> list[tuple[int, int, float, float, float]]:
    cx, cy = center
    edges = []
    for k in range(sectors):
        nxt = k + 1 if sectors != 8 else (k + 1) % 8
        if sectors != 8 and k + 1 >= len(inner):
            break
        theta = math.radians(45 * k + 22.5)
        mx = cx + radius * math.cos(theta)
        my = cy + radius * math.sin(theta)
        for iz in (0, 1):
            edges.append((inner[k][iz], inner[nxt][iz], mx, my, 0.0 if iz == 0 else SPAN))
    return edges


def _block(
    ids: list[int], counts: tuple[int, int, int], grading: tuple[int, int, int]
) -> dict:
    return {"ids": ids, "counts": counts, "grading": grading}


def _add_cartesian_blocks(
    blocks: list[dict],
    cart: dict[tuple[int, int, int], int],
    n_x: list[int],
    n_y: list[int],
    ogrid: set[tuple[int, int]],
) -> None:
    for i, nx in enumerate(n_x):
        for j, ny in enumerate(n_y):
            if (i, j) in ogrid:
                continue
            blocks.append(
                _block(
                    [
                        cart[(i, j, 0)],
                        cart[(i + 1, j, 0)],
                        cart[(i + 1, j + 1, 0)],
                        cart[(i, j + 1, 0)],
                        cart[(i, j, 1)],
                        cart[(i + 1, j, 1)],
                        cart[(i + 1, j + 1, 1)],
                        cart[(i, j + 1, 1)],
                    ],
                    (nx, ny, 1),
                    (1, 1, 1),
                )
            )


def _span_faces(blocks: list[dict]) -> tuple[list[list[int]], list[list[int]]]:
    front = []
    back = []
    for block in blocks:
        v = block["ids"]
        front.append([v[4], v[5], v[6], v[7]])
        back.append([v[0], v[3], v[2], v[1]])
    return front, back


def _tandem_patches(
    cart: dict[tuple[int, int, int], int],
    n_x: list[int],
    n_y: list[int],
    inner: list[list[list[int]]],
) -> tuple[list, list, list, list, list]:
    def gid(ix: int, iy: int, iz: int) -> int:
        return cart[(ix, iy, iz)]

    inlet = []
    outlet = []
    last_x = len(n_x)
    for j in range(len(n_y)):
        inlet.append([gid(0, j, 0), gid(0, j, 1), gid(0, j + 1, 1), gid(0, j + 1, 0)])
        outlet.append(
            [gid(last_x, j, 0), gid(last_x, j + 1, 0), gid(last_x, j + 1, 1), gid(last_x, j, 1)]
        )
    bottom = []
    top = []
    last_y = len(n_y)
    for i in range(len(n_x)):
        bottom.append([gid(i, 0, 0), gid(i + 1, 0, 0), gid(i + 1, 0, 1), gid(i, 0, 1)])
        top.append(
            [gid(i + 1, last_y, 0), gid(i, last_y, 0), gid(i, last_y, 1), gid(i + 1, last_y, 1)]
        )
    walls = []
    for c in range(2):
        faces = []
        for k in range(8):
            nxt = (k + 1) % 8
            faces.append([inner[c][k][0], inner[c][k][1], inner[c][nxt][1], inner[c][nxt][0]])
        walls.append(faces)
    return inlet, outlet, bottom, top, walls


def _mirror_outer_patches(
    cart: dict[tuple[int, int, int], int],
    n_x: list[int],
    n_y: list[int],
    inner: list[list[int]],
) -> tuple[list, list, list, list]:
    def gid(ix: int, iy: int, iz: int) -> int:
        return cart[(ix, iy, iz)]

    inlet = []
    outlet = []
    last_x = len(n_x)
    for j in range(len(n_y)):
        inlet.append([gid(0, j, 0), gid(0, j, 1), gid(0, j + 1, 1), gid(0, j + 1, 0)])
        outlet.append(
            [gid(last_x, j, 0), gid(last_x, j + 1, 0), gid(last_x, j + 1, 1), gid(last_x, j, 1)]
        )
    top = []
    last_y = len(n_y)
    for i in range(len(n_x)):
        top.append(
            [gid(i + 1, last_y, 0), gid(i, last_y, 0), gid(i, last_y, 1), gid(i + 1, last_y, 1)]
        )
    plate = []
    for i in range(len(n_x)):
        if (i, 0) in {(1, 0), (2, 0)}:
            continue
        plate.append([gid(i, 0, 0), gid(i + 1, 0, 0), gid(i + 1, 0, 1), gid(i, 0, 1)])
    plate.append([inner[0][0], gid(3, 0, 0), gid(3, 0, 1), inner[0][1]])
    plate.append([gid(1, 0, 0), inner[4][0], inner[4][1], gid(1, 0, 1)])
    return inlet, outlet, top, plate


def _render(
    verts: list[tuple[float, float, float]],
    blocks: list[dict],
    edges: list[tuple[int, int, float, float, float]],
    boundary: dict[str, list[list[int]]],
    kinds: dict[str, str],
    header: list[str],
) -> str:
    once = _exposed_faces(blocks)
    covered: set[frozenset[int]] = set()
    for name, faces in boundary.items():
        for face in faces:
            key = frozenset(face)
            if key not in once:
                raise ValueError(f"{name} face is not an exposed block face")
            if key in covered:
                raise ValueError(f"{name} face is assigned twice")
            covered.add(key)
    if once - covered:
        raise ValueError(f"{len(once - covered)} exposed faces have no patch")
    cells = sum(b["counts"][0] * b["counts"][1] * b["counts"][2] for b in blocks)
    lines = [
        "FoamFile",
        "{",
        "    version     2.0;",
        "    format      ascii;",
        "    class       dictionary;",
        "    object      blockMeshDict;",
        "}",
        "// * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * //",
        *header,
        f"// {len(blocks)} hex blocks, {cells} cells.",
        "",
        "scale   1;",
        "",
        "vertices",
        "(",
    ]
    for i, (x, y, z) in enumerate(verts):
        lines.append(f"    ({fmt(x)} {fmt(y)} {fmt(z)}) // {i}")
    lines.extend([");", "", "blocks", "("])
    for block in blocks:
        ids = " ".join(str(i) for i in block["ids"])
        nx, ny, nz = block["counts"]
        gx, gy, gz = block["grading"]
        lines.append(f"    hex ({ids}) ({nx} {ny} {nz}) simpleGrading ({gx} {gy} {gz})")
    lines.extend([");", "", "edges", "("])
    for a, b, x, y, z in edges:
        lines.append(f"    arc {a} {b} ({fmt(x)} {fmt(y)} {fmt(z)})")
    lines.extend([");", "", "boundary", "("])
    for name, faces in boundary.items():
        lines.append(f"    {name}")
        lines.append("    {")
        lines.append(f"        type {kinds[name]};")
        lines.append("        faces")
        lines.append("        (")
        for face in faces:
            lines.append(f"            ({' '.join(str(i) for i in face)})")
        lines.append("        );")
        lines.append("    }")
    lines.extend(
        [
            ");",
            "",
            "mergePatchPairs",
            "(",
            ");",
            "",
            "// ************************************************************************* //",
            "",
        ]
    )
    return "\n".join(lines)


def _exposed_faces(blocks: list[dict]) -> set[frozenset[int]]:
    specs = [
        (lambda v: [v[0], v[1], v[2], v[3]], (0, 1)),
        (lambda v: [v[4], v[5], v[6], v[7]], (0, 1)),
        (lambda v: [v[0], v[1], v[5], v[4]], (0, 2)),
        (lambda v: [v[3], v[2], v[6], v[7]], (0, 2)),
        (lambda v: [v[0], v[3], v[7], v[4]], (1, 2)),
        (lambda v: [v[1], v[2], v[6], v[5]], (1, 2)),
    ]
    seen: dict[frozenset[int], tuple[int, int]] = {}
    once: set[frozenset[int]] = set()
    for block in blocks:
        counts = block["counts"]
        for spec, axes in specs:
            key = frozenset(spec(block["ids"]))
            pair = tuple(sorted((counts[axes[0]], counts[axes[1]])))
            if key in seen:
                if seen[key] != pair:
                    raise ValueError("Cell counts do not match on an internal face")
                once.discard(key)
            else:
                seen[key] = pair
                once.add(key)
    return once
