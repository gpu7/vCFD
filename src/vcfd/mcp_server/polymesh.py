"""Cell centres and volumes from an ASCII OpenFOAM polyMesh.

The face-pyramid formulas match primitiveMesh::calcCellCentresAndVols:
an estimated centre is the average of the face centres, and each face
contributes a pyramid. Face area points from owner to neighbour.
"""

from __future__ import annotations

import math
import re
from pathlib import Path

_LIST_START = re.compile(r"(\d+)\s*\(")
_POINT = re.compile(r"\(([^)]*)\)")
_FACE = re.compile(r"(\d+)\s*\(([^)]*)\)")
_LABEL = re.compile(r"-?\d+")


def read_cell_centres_and_volumes(
    poly_dir: Path,
) -> tuple[list[tuple[float, float, float]], list[float]]:
    """Return one centre and one volume per cell.

    Reads ``points``, ``faces``, ``owner``, and ``neighbour``. A truncated
    list or a non-positive volume raises ValueError.
    """
    points = _read_points(poly_dir / "points")
    faces = _read_faces(poly_dir / "faces")
    owner = _read_labels(poly_dir / "owner", what="owner")
    neighbour = _read_labels(poly_dir / "neighbour", what="neighbour")
    if len(owner) != len(faces):
        raise ValueError(
            f"polyMesh owner has {len(owner)} labels and faces has {len(faces)}."
        )
    if len(neighbour) > len(faces):
        raise ValueError(
            f"polyMesh neighbour has {len(neighbour)} labels; faces has {len(faces)}."
        )
    n_cells = 0
    if owner:
        n_cells = max(owner) + 1
    if neighbour:
        n_cells = max(n_cells, max(neighbour) + 1)
    if n_cells < 1:
        raise ValueError("polyMesh has no cells.")

    face_centres: list[tuple[float, float, float]] = []
    face_areas: list[tuple[float, float, float]] = []
    for verts in faces:
        if len(verts) < 3:
            raise ValueError("polyMesh face has fewer than 3 vertices.")
        try:
            pts = [points[index] for index in verts]
        except IndexError as exc:
            raise ValueError("polyMesh face references a missing point.") from exc
        centre, area = _face_centre_and_area(pts)
        face_centres.append(centre)
        face_areas.append(area)

    estimate = [[0.0, 0.0, 0.0] for _ in range(n_cells)]
    face_count = [0] * n_cells
    for face_i, centre in enumerate(face_centres):
        cells = [owner[face_i]]
        if face_i < len(neighbour):
            cells.append(neighbour[face_i])
        for cell in cells:
            estimate[cell][0] += centre[0]
            estimate[cell][1] += centre[1]
            estimate[cell][2] += centre[2]
            face_count[cell] += 1
    for cell, count in enumerate(face_count):
        if count < 4:
            raise ValueError(f"Cell {cell} has {count} faces; need at least 4.")
        estimate[cell][0] /= count
        estimate[cell][1] /= count
        estimate[cell][2] /= count

    # pyr3 is three times the pyramid volume. The factor cancels in the centre.
    weighted = [[0.0, 0.0, 0.0] for _ in range(n_cells)]
    pyr3 = [0.0] * n_cells
    n_internal = len(neighbour)
    for face_i, centre in enumerate(face_centres):
        area = face_areas[face_i]
        _accumulate(
            weighted,
            pyr3,
            cell=owner[face_i],
            centre=centre,
            area=area,
            estimate=estimate[owner[face_i]],
            sign=1.0,
        )
        if face_i < n_internal:
            _accumulate(
                weighted,
                pyr3,
                cell=neighbour[face_i],
                centre=centre,
                area=area,
                estimate=estimate[neighbour[face_i]],
                sign=-1.0,
            )

    centres: list[tuple[float, float, float]] = []
    volumes: list[float] = []
    for cell in range(n_cells):
        volume = pyr3[cell] / 3.0
        if volume <= 0.0 or not math.isfinite(volume):
            raise ValueError(
                f"Cell {cell} volume is {volume}, not positive. "
                "The polyMesh face order may be wrong."
            )
        scale = pyr3[cell]
        centres.append(
            (
                weighted[cell][0] / scale,
                weighted[cell][1] / scale,
                weighted[cell][2] / scale,
            )
        )
        volumes.append(volume)
    return centres, volumes


def _accumulate(
    weighted: list[list[float]],
    pyr3: list[float],
    *,
    cell: int,
    centre: tuple[float, float, float],
    area: tuple[float, float, float],
    estimate: list[float],
    sign: float,
) -> None:
    delta = (
        centre[0] - estimate[0],
        centre[1] - estimate[1],
        centre[2] - estimate[2],
    )
    pyramid = sign * (
        area[0] * delta[0] + area[1] * delta[1] + area[2] * delta[2]
    )
    pyr_centre = (
        0.75 * centre[0] + 0.25 * estimate[0],
        0.75 * centre[1] + 0.25 * estimate[1],
        0.75 * centre[2] + 0.25 * estimate[2],
    )
    weighted[cell][0] += pyramid * pyr_centre[0]
    weighted[cell][1] += pyramid * pyr_centre[1]
    weighted[cell][2] += pyramid * pyr_centre[2]
    pyr3[cell] += pyramid


def _face_centre_and_area(
    pts: list[tuple[float, float, float]],
) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    count = len(pts)
    cx = sum(point[0] for point in pts) / count
    cy = sum(point[1] for point in pts) / count
    cz = sum(point[2] for point in pts) / count
    area = [0.0, 0.0, 0.0]
    sum_mag = 0.0
    sum_ac = [0.0, 0.0, 0.0]
    for index, first in enumerate(pts):
        second = pts[(index + 1) % count]
        cross = _cross(
            (first[0] - cx, first[1] - cy, first[2] - cz),
            (second[0] - cx, second[1] - cy, second[2] - cz),
        )
        area[0] += 0.5 * cross[0]
        area[1] += 0.5 * cross[1]
        area[2] += 0.5 * cross[2]
        magnitude = math.sqrt(cross[0] ** 2 + cross[1] ** 2 + cross[2] ** 2)
        sum_mag += magnitude
        sum_ac[0] += magnitude * (cx + first[0] + second[0])
        sum_ac[1] += magnitude * (cy + first[1] + second[1])
        sum_ac[2] += magnitude * (cz + first[2] + second[2])
    if sum_mag <= 1e-30:
        return (cx, cy, cz), (area[0], area[1], area[2])
    return (
        (
            sum_ac[0] / (3.0 * sum_mag),
            sum_ac[1] / (3.0 * sum_mag),
            sum_ac[2] / (3.0 * sum_mag),
        ),
        (area[0], area[1], area[2]),
    )


def _cross(
    left: tuple[float, float, float],
    right: tuple[float, float, float],
) -> tuple[float, float, float]:
    return (
        left[1] * right[2] - left[2] * right[1],
        left[2] * right[0] - left[0] * right[2],
        left[0] * right[1] - left[1] * right[0],
    )


def _after_header(text: str) -> str:
    match = re.search(r"FoamFile\s*\{", text)
    if not match:
        return text
    depth = 1
    index = match.end()
    while index < len(text) and depth:
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
        index += 1
    return text[index:]


def _list_body(text: str, *, what: str) -> tuple[int, str]:
    rest = _after_header(text)
    match = _LIST_START.search(rest)
    if not match:
        raise ValueError(f"polyMesh {what} is missing its list.")
    count = int(match.group(1))
    index = match.end()
    depth = 1
    start = index
    while index < len(rest):
        char = rest[index]
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return count, rest[start:index]
        index += 1
    raise ValueError(f"polyMesh {what} list is truncated.")


def _read_points(path: Path) -> list[tuple[float, float, float]]:
    count, body = _list_body(_read_text(path), what="points")
    points: list[tuple[float, float, float]] = []
    for match in _POINT.finditer(body):
        parts = match.group(1).split()
        if len(parts) < 3:
            raise ValueError("polyMesh points entry is not a vector.")
        points.append((float(parts[0]), float(parts[1]), float(parts[2])))
    if len(points) != count:
        raise ValueError(
            f"polyMesh points has {len(points)} entries; the header says {count}."
        )
    return points


def _read_faces(path: Path) -> list[list[int]]:
    count, body = _list_body(_read_text(path), what="faces")
    faces: list[list[int]] = []
    for match in _FACE.finditer(body):
        expected = int(match.group(1))
        vertices = [int(part) for part in match.group(2).split()]
        if len(vertices) != expected:
            raise ValueError(
                f"polyMesh face lists {expected} vertices and has {len(vertices)}."
            )
        faces.append(vertices)
    if len(faces) != count:
        raise ValueError(
            f"polyMesh faces has {len(faces)} entries; the header says {count}."
        )
    return faces


def _read_labels(path: Path, *, what: str) -> list[int]:
    count, body = _list_body(_read_text(path), what=what)
    labels = [int(part) for part in _LABEL.findall(body)]
    if len(labels) != count:
        raise ValueError(
            f"polyMesh {what} has {len(labels)} labels; the header says {count}."
        )
    return labels


def _read_text(path: Path) -> str:
    if not path.is_file():
        raise ValueError(f"polyMesh {path.name} is missing.")
    return path.read_text(encoding="utf-8", errors="replace")
