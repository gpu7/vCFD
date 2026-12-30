"""Parse OpenFOAM ``sets`` raw ``.xy`` samples.

OpenFOAM writes scalar fields before vector fields, regardless of the
order in ``fields (U p)``. The file name follows that written order, for
example ``axis_p_U.xy`` with columns ``x p Ux Uy Uz``. Column order is
derived from the file name and that documented type ordering so pressure
is never read as velocity.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

_NUMBER = re.compile(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?")

# Rank matches OpenFOAM sets writers: scalars, then vectors, then tensors.
_SCALAR_FIELDS = frozenset(
    {
        "p",
        "p_rgh",
        "T",
        "k",
        "epsilon",
        "omega",
        "nut",
        "nuTilda",
        "alphat",
        "rho",
        "phi",
        "nu",
        "mu",
        "Cp",
        "kappa",
        "yPlus",
        "Q",
        "pMean",
    }
)
_VECTOR_FIELDS = frozenset(
    {
        "U",
        "UMean",
        "URel",
        "wallShearStress",
        "vorticity",
        "n",
    }
)
_SYMM_TENSOR_FIELDS = frozenset({"R", "sigma", "UPrime2Mean", "RMean"})
_TENSOR_FIELDS = frozenset({"gradU"})
_TYPE_RANK = {"scalar": 0, "vector": 1, "symmTensor": 2, "tensor": 3}
_TYPE_WIDTH = {"scalar": 1, "vector": 3, "symmTensor": 6, "tensor": 9}


def parse_sets_xy(path: Path | str, text: str | None = None) -> list[dict[str, Any]]:
    """Return sampled rows with named field components.

    Each row has ``coord`` (the first column: x, distance, or similar) and
    one entry per field. Scalars are floats. Vectors are ``(x, y, z)``.
    """
    file_path = Path(path)
    payload = text if text is not None else file_path.read_text(encoding="utf-8", errors="replace")
    rows_raw = _numeric_rows(payload)
    if not rows_raw:
        return []
    fields = _fields_from_filename(file_path.name)
    columns = _column_map(fields, n_values=len(rows_raw[0]), header=_header_tokens(payload))
    parsed: list[dict[str, Any]] = []
    for numbers in rows_raw:
        if len(numbers) < 2:
            continue
        row: dict[str, Any] = {"coord": numbers[0]}
        for name, spec in columns.items():
            start = spec["start"]
            width = spec["width"]
            chunk = numbers[start : start + width]
            if len(chunk) < width:
                continue
            row[name] = chunk[0] if width == 1 else tuple(chunk)
        parsed.append(row)
    return parsed


def axial_velocity(row: dict[str, Any]) -> float | None:
    """Axial velocity Ux from a parsed row. Pressure is never used."""
    velocity = row.get("U")
    if isinstance(velocity, tuple) and velocity:
        return float(velocity[0])
    if isinstance(velocity, (int, float)):
        return float(velocity)
    return None


def max_axial_velocity(
    rows: list[dict[str, Any]],
    *,
    x_min: float | None = None,
    x_max: float | None = None,
) -> tuple[float, float] | None:
    """Return ``(Ux, coord)`` of the maximum Ux, optionally inside a window."""
    best: tuple[float, float] | None = None
    for row in rows:
        coord = row.get("coord")
        speed = axial_velocity(row)
        if not isinstance(coord, (int, float)) or speed is None:
            continue
        if x_min is not None and coord < x_min:
            continue
        if x_max is not None and coord > x_max:
            continue
        if best is None or speed > best[0]:
            best = (float(speed), float(coord))
    return best


def _numeric_rows(text: str) -> list[list[float]]:
    rows: list[list[float]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        numbers = [float(token) for token in _NUMBER.findall(line)]
        if numbers:
            rows.append(numbers)
    return rows


def _header_tokens(text: str) -> list[str]:
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if not line.startswith("#"):
            return []
        tokens = line.lstrip("#").replace(",", " ").split()
        if tokens:
            return tokens
    return []


def _fields_from_filename(name: str) -> list[str]:
    stem = name
    for suffix in (".xy", ".XY", ".csv"):
        if stem.endswith(suffix):
            stem = stem[: -len(suffix)]
            break
    parts = [part for part in stem.split("_") if part]
    if len(parts) < 2:
        return []
    return parts[1:]


def _field_type(name: str) -> str:
    if name in _SCALAR_FIELDS:
        return "scalar"
    if name in _SYMM_TENSOR_FIELDS:
        return "symmTensor"
    if name in _TENSOR_FIELDS:
        return "tensor"
    if name in _VECTOR_FIELDS or name.startswith("U"):
        return "vector"
    # Unknown names default to scalar. Velocity-like names were caught above.
    return "scalar"


def _ordered_fields(fields: list[str]) -> list[str]:
    indexed = list(enumerate(fields))
    indexed.sort(key=lambda item: (_TYPE_RANK[_field_type(item[1])], item[0]))
    return [name for _, name in indexed]


def _column_map(
    fields: list[str],
    *,
    n_values: int,
    header: list[str],
) -> dict[str, dict[str, int]]:
    header_map = _columns_from_header(header, n_values=n_values)
    if header_map:
        return header_map
    ordered = _ordered_fields(fields) if fields else []
    mapped = _assign_columns(ordered)
    expected = 1 + sum(spec["width"] for spec in mapped.values())
    if mapped and expected == n_values:
        return mapped
    # File name listed fields in dictionary order; try that if type order
    # does not match the row width.
    listed = _assign_columns(fields)
    listed_width = 1 + sum(spec["width"] for spec in listed.values())
    if listed and listed_width == n_values:
        return listed
    if mapped:
        return mapped
    return _infer_from_width(n_values)


def _columns_from_header(header: list[str], *, n_values: int) -> dict[str, dict[str, int]]:
    if len(header) != n_values:
        return {}
    lowered = [token.lower().replace("-", "_") for token in header]
    mapped: dict[str, dict[str, int]] = {}
    index = 1
    while index < len(header):
        token = header[index]
        key = lowered[index]
        if key in {"ux", "u_x", "u:0"} and index + 2 < len(header):
            mapped["U"] = {"start": index, "width": 3}
            index += 3
            continue
        if token in _VECTOR_FIELDS or token.startswith("U"):
            mapped[token] = {"start": index, "width": 3}
            index += 3
            continue
        mapped[token] = {"start": index, "width": 1}
        index += 1
    return mapped


def _assign_columns(fields: list[str]) -> dict[str, dict[str, int]]:
    mapped: dict[str, dict[str, int]] = {}
    cursor = 1
    for name in fields:
        width = _TYPE_WIDTH[_field_type(name)]
        mapped[name] = {"start": cursor, "width": width}
        cursor += width
    return mapped


def _infer_from_width(n_values: int) -> dict[str, dict[str, int]]:
    # x Ux Uy Uz
    if n_values == 4:
        return {"U": {"start": 1, "width": 3}}
    # OpenFOAM type order for (U p): x p Ux Uy Uz
    if n_values == 5:
        return {"p": {"start": 1, "width": 1}, "U": {"start": 2, "width": 3}}
    # x Ux
    if n_values == 2:
        return {"U": {"start": 1, "width": 1}}
    return {}
