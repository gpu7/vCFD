"""Lightweight sampling of OpenFOAM ASCII result fields (no OF library link)."""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

from vcfd.mcp_server.polymesh import read_cell_centres_and_volumes


def latest_result_time(case_dir: Path) -> str | None:
    times: list[tuple[float, str]] = []
    for p in case_dir.iterdir():
        if not p.is_dir():
            continue
        name = p.name
        if name in {"0", "0.orig"}:
            continue
        try:
            t = float(name)
        except ValueError:
            continue
        if (p / "U").is_file():
            times.append((t, name))
    if not times:
        return None
    times.sort(key=lambda x: x[0])
    return times[-1][1]


def parse_vector_internal_field(path: Path) -> list[tuple[float, float, float]]:
    """Parse volVectorField internalField (uniform or nonuniform ASCII)."""
    text = path.read_text(encoding="utf-8", errors="replace")
    m = re.search(
        r"internalField\s+uniform\s+\(\s*([^\)]+)\)\s*;",
        text,
    )
    if m:
        comps = [float(x) for x in m.group(1).split()]
        # Single value — treat as one cell; caller may expand.
        x = comps[0]
        y = comps[1] if len(comps) > 1 else 0.0
        z = comps[2] if len(comps) > 2 else 0.0
        return [(x, y, z)]

    m = re.search(
        r"internalField\s+nonuniform\s+List<vector>\s*\n\s*(\d+)\s*\n\s*\(",
        text,
    )
    if not m:
        raise ValueError(f"Could not parse vector internalField in {path}")
    n = int(m.group(1))
    start = m.end()
    # Read vectors until matching close paren at list end — scan line by line.
    vectors: list[tuple[float, float, float]] = []
    for line in text[start:].splitlines():
        line = line.strip()
        if not line or line.startswith("//"):
            continue
        if line.startswith(")"):
            break
        if line.startswith("(") and ")" in line:
            inner = line.strip("(),;")
            parts = inner.split()
            if len(parts) >= 3:
                vectors.append((float(parts[0]), float(parts[1]), float(parts[2])))
        if len(vectors) >= n:
            break
    if len(vectors) != n:
        raise ValueError(f"Expected {n} vectors, got {len(vectors)} in {path}")
    return vectors


def parse_scalar_internal_field(path: Path) -> list[float]:
    text = path.read_text(encoding="utf-8", errors="replace")
    m = re.search(r"internalField\s+uniform\s+([0-9.eE+-]+)\s*;", text)
    if m:
        return [float(m.group(1))]
    m = re.search(
        r"internalField\s+nonuniform\s+List<scalar>\s*\n\s*(\d+)\s*\n\s*\(",
        text,
    )
    if not m:
        raise ValueError(f"Could not parse scalar internalField in {path}")
    n = int(m.group(1))
    start = m.end()
    values: list[float] = []
    for line in text[start:].splitlines():
        line = line.strip().rstrip(";")
        if not line or line.startswith("//"):
            continue
        if line.startswith(")"):
            break
        try:
            values.append(float(line))
        except ValueError:
            continue
        if len(values) >= n:
            break
    if len(values) != n:
        raise ValueError(f"Expected {n} scalars, got {len(values)} in {path}")
    return values


def sample_pipe_results(
    case_dir: Path,
    *,
    n_axial: int,
    n_radial: int,
    radius: float,
    time_name: str | None = None,
) -> dict[str, Any]:
    """Sample structured half-channel results for Poiseuille comparison.

    Assumes a blockMesh hex ``(n_axial, n_radial, 1)`` with axial index ``i``
    fastest, then radial index ``j``. A uniform ``internalField`` is applied to
    every cell. A nonuniform field must contain exactly ``n_axial * n_radial``
    values. Missing or truncated ``U`` or ``p`` raises.

    ``delta_p_kinematic`` is the inlet-band mean minus the outlet-band mean.
    Incompressible OpenFOAM stores that difference as ``p/ρ`` (m²/s²).
    """
    if n_axial < 2 or n_radial < 1:
        raise ValueError(
            "Need at least 2 axial cells and 1 radial cell to sample the pipe profile "
            f"(got n_axial={n_axial}, n_radial={n_radial})."
        )
    if radius <= 0:
        raise ValueError("Pipe radius must be positive.")

    tdir = _resolve_time_dir(case_dir, time_name)
    u_path = tdir / "U"
    p_path = tdir / "p"
    if not u_path.is_file():
        raise FileNotFoundError(
            f"Velocity field U is missing in time directory '{tdir.name}'."
        )
    if not p_path.is_file():
        raise FileNotFoundError(
            f"Pressure field p is missing in time directory '{tdir.name}'."
        )

    n_cells = n_axial * n_radial
    try:
        u_raw = parse_vector_internal_field(u_path)
    except ValueError as exc:
        raise ValueError(
            f"Velocity field U in time directory '{tdir.name}' is unreadable: {exc}"
        ) from exc
    try:
        p_raw = parse_scalar_internal_field(p_path)
    except ValueError as exc:
        raise ValueError(
            f"Pressure field p in time directory '{tdir.name}' is unreadable: {exc}"
        ) from exc

    u_field = _require_cell_count(u_raw, n_cells, field="U", time_name=tdir.name)
    p_field = _require_cell_count(p_raw, n_cells, field="p", time_name=tdir.name)

    # Cell-center y for uniform radial spacing from 0..radius: j+0.5.
    # Average Ux over the axial direction for each radial band.
    ux_by_j: list[list[float]] = [[] for _ in range(n_radial)]
    for idx, (ux, _uy, _uz) in enumerate(u_field):
        j = idx // n_axial
        ux_by_j[j].append(ux)

    radii: list[float] = []
    numerical_u: list[float] = []
    for j in range(n_radial):
        if not ux_by_j[j]:
            continue
        y = (j + 0.5) / n_radial * radius
        radii.append(y)
        numerical_u.append(sum(ux_by_j[j]) / len(ux_by_j[j]))
    if not radii:
        raise ValueError(
            f"No radial velocity samples extracted from time directory '{tdir.name}'."
        )

    ux_all = [u[0] for u in u_field]
    inlet_p: list[float] = []
    outlet_p: list[float] = []
    for j in range(n_radial):
        base = j * n_axial
        inlet_p.append(p_field[base])
        outlet_p.append(p_field[base + n_axial - 1])
    delta_p_num = (sum(inlet_p) / len(inlet_p)) - (sum(outlet_p) / len(outlet_p))

    return {
        "time": tdir.name,
        "n_cells": len(u_field),
        "n_axial": n_axial,
        "n_radial": n_radial,
        "radii": radii,
        "u_axial_mean_by_radius": numerical_u,
        "u_max": max(ux_all),
        "u_mean": sum(ux_all) / len(ux_all),
        "delta_p_kinematic": delta_p_num,
    }


def sample_planar_channel(
    case_dir: Path,
    *,
    n_x: int,
    n_y: int,
    n_z: int,
    x_bounds: tuple[float, float],
    y_bounds: tuple[float, float],
    sample_x_min: float,
    sample_x_max: float,
    time_name: str | None = None,
) -> dict[str, Any]:
    """Average Ux on y-bands inside an x window of a structured channel.

    Cell order matches blockMesh for one hex: x index is fastest, then y,
    then z. Index is ``i + n_x * (j + n_y * k)``. A uniform field is expanded
    to every cell. A nonuniform field must contain ``n_x * n_y * n_z`` values.
    Missing or truncated ``U`` or ``p`` raises.

    Pressure uses the first and last axial stations in the window. Those are
    cell centers, so the span is smaller than the requested x limits.
    """
    if n_x < 2 or n_y < 1 or n_z < 1:
        raise ValueError(
            "Need at least 2 axial cells and 1 cell in y and z "
            f"(got {n_x} x {n_y} x {n_z})."
        )
    if sample_x_max <= sample_x_min:
        raise ValueError("Sample window max must be greater than min.")
    x0, x1 = x_bounds
    y0, y1 = y_bounds
    if x1 <= x0 or y1 == y0:
        raise ValueError("Channel x and y bounds must have a positive span.")

    tdir = _resolve_time_dir(case_dir, time_name)
    u_path = tdir / "U"
    p_path = tdir / "p"
    if not u_path.is_file():
        raise FileNotFoundError(
            f"Velocity field U is missing in time directory '{tdir.name}'."
        )
    if not p_path.is_file():
        raise FileNotFoundError(
            f"Pressure field p is missing in time directory '{tdir.name}'."
        )

    n_cells = n_x * n_y * n_z
    try:
        u_raw = parse_vector_internal_field(u_path)
    except ValueError as exc:
        raise ValueError(
            f"Velocity field U in time directory '{tdir.name}' is unreadable: {exc}"
        ) from exc
    try:
        p_raw = parse_scalar_internal_field(p_path)
    except ValueError as exc:
        raise ValueError(
            f"Pressure field p in time directory '{tdir.name}' is unreadable: {exc}"
        ) from exc
    u_field = _require_cell_count(u_raw, n_cells, field="U", time_name=tdir.name)
    p_field = _require_cell_count(p_raw, n_cells, field="p", time_name=tdir.name)

    def x_center(i: int) -> float:
        return x0 + (i + 0.5) / n_x * (x1 - x0)

    window_i = [
        i
        for i in range(n_x)
        if sample_x_min <= x_center(i) <= sample_x_max
    ]
    if len(window_i) < 2:
        raise ValueError(
            f"Sample window x=[{sample_x_min:g}, {sample_x_max:g}] contains "
            f"{len(window_i)} axial cell(s); need at least 2."
        )

    y_positions: list[float] = []
    numerical_u: list[float] = []
    for j in range(n_y):
        samples: list[float] = []
        for k in range(n_z):
            for i in window_i:
                idx = i + n_x * (j + n_y * k)
                samples.append(u_field[idx][0])
        y_positions.append(y0 + (j + 0.5) / n_y * (y1 - y0))
        numerical_u.append(sum(samples) / len(samples))

    def mean_p(i: int) -> float:
        values = [
            p_field[i + n_x * (j + n_y * k)]
            for k in range(n_z)
            for j in range(n_y)
        ]
        return sum(values) / len(values)

    i_up = window_i[0]
    i_down = window_i[-1]
    x_up = x_center(i_up)
    x_down = x_center(i_down)
    window_dx = x_down - x_up
    if window_dx <= 0:
        raise ValueError("Sample window has no axial span between cell centers.")

    window_speed = [
        u_field[i + n_x * (j + n_y * k)][0]
        for k in range(n_z)
        for j in range(n_y)
        for i in window_i
    ]
    return {
        "time": tdir.name,
        "n_cells": n_cells,
        "n_x": n_x,
        "n_y": n_y,
        "n_z": n_z,
        "y": y_positions,
        "u_axial_mean_by_y": numerical_u,
        "u_max": max(window_speed),
        "sample_x_min": sample_x_min,
        "sample_x_max": sample_x_max,
        "x_up": x_up,
        "x_down": x_down,
        "delta_p_window_kinematic": mean_p(i_up) - mean_p(i_down),
        "window_dx": window_dx,
        "n_axial_in_window": len(window_i),
    }


def sample_pipe_3d(
    case_dir: Path,
    *,
    radius: float,
    sample_x_min: float,
    sample_x_max: float,
    time_name: str | None = None,
    n_radial_bins: int = 10,
) -> dict[str, Any]:
    """Sample a 3D pipe by cell centre, not by block order.

    Cells whose centre x lies in the window are compared at their own
    radius ``sqrt(y² + z²)``. Pressure uses the first and last axial
    stations in that window. Volumes from ``constant/polyMesh`` weight
    those means when the count matches the centres. A ``C`` field, when
    present, supplies the centres instead of the mesh.

    Missing or truncated ``U``, ``p``, or centres, or a count mismatch,
    raises.
    """
    if radius <= 0:
        raise ValueError("Pipe radius must be positive.")
    if sample_x_max <= sample_x_min:
        raise ValueError("Sample window max must be greater than min.")
    if n_radial_bins < 1:
        raise ValueError("Need at least one radial bin.")

    tdir = _resolve_time_dir(case_dir, time_name)
    u_path = tdir / "U"
    p_path = tdir / "p"
    if not u_path.is_file():
        raise FileNotFoundError(
            f"Velocity field U is missing in time directory '{tdir.name}'."
        )
    if not p_path.is_file():
        raise FileNotFoundError(
            f"Pressure field p is missing in time directory '{tdir.name}'."
        )

    centres, volumes, source = _cell_geometry(case_dir, tdir)
    n_cells = len(centres)
    if n_cells < 1:
        raise ValueError(f"No cell centres found for time directory '{tdir.name}'.")
    try:
        u_raw = parse_vector_internal_field(u_path)
    except ValueError as exc:
        raise ValueError(
            f"Velocity field U in time directory '{tdir.name}' is unreadable: {exc}"
        ) from exc
    try:
        p_raw = parse_scalar_internal_field(p_path)
    except ValueError as exc:
        raise ValueError(
            f"Pressure field p in time directory '{tdir.name}' is unreadable: {exc}"
        ) from exc
    u_field = _require_cell_count(u_raw, n_cells, field="U", time_name=tdir.name)
    p_field = _require_cell_count(p_raw, n_cells, field="p", time_name=tdir.name)
    weighted = volumes is not None and len(volumes) == n_cells

    window = [
        index
        for index, centre in enumerate(centres)
        if sample_x_min <= centre[0] <= sample_x_max
    ]
    if len(window) < 2:
        raise ValueError(
            f"Sample window x=[{sample_x_min:g}, {sample_x_max:g}] contains "
            f"{len(window)} cell(s); need at least 2."
        )

    radii: list[float] = []
    speeds: list[float] = []
    bin_members: list[list[int]] = [[] for _ in range(n_radial_bins)]
    for index in window:
        centre = centres[index]
        radial = _pipe_radius(centre[1], centre[2], radius)
        radii.append(radial)
        speeds.append(u_field[index][0])
        bin_index = int(radial / radius * n_radial_bins)
        if bin_index >= n_radial_bins:
            bin_index = n_radial_bins - 1
        bin_members[bin_index].append(len(radii) - 1)

    groups = _group_by_x(window, centres)
    if len(groups) < 2:
        raise ValueError(
            "Sample window has fewer than 2 axial stations. "
            "Widen the window or check the cell centres."
        )
    first = groups[0]
    last = groups[-1]
    x_first = sum(centres[index][0] for index in first) / len(first)
    x_last = sum(centres[index][0] for index in last) / len(last)
    window_dx = x_last - x_first
    if window_dx <= 0:
        raise ValueError("Sample window has no axial span between cell centres.")

    radial_bins: list[dict[str, float | int]] = []
    width = radius / n_radial_bins
    for bin_index, members in enumerate(bin_members):
        if not members:
            continue
        r_mean = sum(radii[slot] for slot in members) / len(members)
        u_mean_bin = sum(speeds[slot] for slot in members) / len(members)
        radial_bins.append(
            {
                "r_min": bin_index * width,
                "r_max": (bin_index + 1) * width,
                "r_mean": r_mean,
                "u_mean": u_mean_bin,
                "n_cells": len(members),
            }
        )

    return {
        "time": tdir.name,
        "n_cells": n_cells,
        "n_cells_window": len(window),
        "cell_centres_source": source,
        "pressure_average_weighted": weighted,
        "radii": radii,
        "u_axial": speeds,
        "u_max": max(speeds),
        "u_mean": sum(speeds) / len(speeds),
        "radial_bins": radial_bins,
        "p_first": _station_pressure(first, p_field, volumes, weighted=weighted),
        "p_last": _station_pressure(last, p_field, volumes, weighted=weighted),
        "x_first": x_first,
        "x_last": x_last,
        "window_dx": window_dx,
        "sample_x_min": sample_x_min,
        "sample_x_max": sample_x_max,
    }


def _cell_geometry(
    case_dir: Path,
    tdir: Path,
) -> tuple[list[tuple[float, float, float]], list[float] | None, str]:
    """Centres from ``C`` when that file exists, otherwise from polyMesh."""
    c_path = tdir / "C"
    centres_from_c: list[tuple[float, float, float]] | None = None
    if c_path.is_file():
        try:
            centres_from_c = parse_vector_internal_field(c_path)
        except ValueError as exc:
            raise ValueError(
                f"Cell-centre field C in time directory '{tdir.name}' "
                f"is unreadable: {exc}"
            ) from exc

    volumes: list[float] | None = None
    centres_from_mesh: list[tuple[float, float, float]] | None = None
    poly = case_dir / "constant" / "polyMesh"
    mesh_names = ("points", "faces", "owner", "neighbour")
    if all((poly / name).is_file() for name in mesh_names):
        try:
            centres_from_mesh, volumes = read_cell_centres_and_volumes(poly)
        except (OSError, ValueError) as exc:
            if centres_from_c is None:
                raise ValueError(
                    f"Cell centres in constant/polyMesh are unreadable: {exc}"
                ) from exc
            volumes = None

    if centres_from_c is not None:
        if volumes is not None and len(volumes) != len(centres_from_c):
            volumes = None
        return centres_from_c, volumes, "C"
    if centres_from_mesh is not None:
        return centres_from_mesh, volumes, "polyMesh"
    raise FileNotFoundError(
        f"Cell centres are missing for time directory '{tdir.name}'. "
        "Need constant/polyMesh (points, faces, owner, neighbour) or a C field."
    )


def plane_pressure_band(
    case_dir: Path,
    *,
    x_target: float,
    time_name: str | None = None,
) -> dict[str, Any]:
    """Volume-weighted pressure on the axial station nearest ``x_target``."""
    tdir = _resolve_time_dir(case_dir, time_name)
    p_path = tdir / "p"
    if not p_path.is_file():
        raise FileNotFoundError(
            f"Pressure field p is missing in time directory '{tdir.name}'."
        )
    centres, volumes, source = _cell_geometry(case_dir, tdir)
    n_cells = len(centres)
    if n_cells < 1:
        raise ValueError(f"No cell centres found for time directory '{tdir.name}'.")
    try:
        p_raw = parse_scalar_internal_field(p_path)
    except ValueError as exc:
        raise ValueError(
            f"Pressure field p in time directory '{tdir.name}' is unreadable: {exc}"
        ) from exc
    p_field = _require_cell_count(p_raw, n_cells, field="p", time_name=tdir.name)
    weighted = volumes is not None and len(volumes) == n_cells
    groups = _group_by_x(list(range(n_cells)), centres)
    if not groups:
        raise ValueError("No axial stations were found for the pressure band.")

    def station_x(group: list[int]) -> float:
        return sum(centres[index][0] for index in group) / len(group)

    nearest = min(groups, key=lambda group: abs(station_x(group) - x_target))
    x_station = station_x(nearest)
    return {
        "time": tdir.name,
        "x_target": x_target,
        "x_station": x_station,
        "p": _station_pressure(nearest, p_field, volumes, weighted=weighted),
        "n_cells": len(nearest),
        "cell_centres_source": source,
        "pressure_average_weighted": weighted,
    }


def _pipe_radius(y: float, z: float, radius: float) -> float:
    radial = math.hypot(y, z)
    if radial > radius + 1e-6:
        raise ValueError(
            f"Cell centre radius {radial:.6g} m is outside the pipe radius {radius:g} m."
        )
    return min(radial, radius)


def _group_by_x(
    indices: list[int],
    centres: list[tuple[float, float, float]],
    tol: float = 1e-6,
) -> list[list[int]]:
    ordered = sorted(indices, key=lambda index: centres[index][0])
    groups: list[list[int]] = []
    for index in ordered:
        x_value = centres[index][0]
        if not groups or x_value - centres[groups[-1][0]][0] > tol:
            groups.append([index])
        else:
            groups[-1].append(index)
    return groups


def _station_pressure(
    indices: list[int],
    pressure: list[float],
    volumes: list[float] | None,
    *,
    weighted: bool,
) -> float:
    if weighted:
        assert volumes is not None
        weight = sum(volumes[index] for index in indices)
        if weight <= 0:
            raise ValueError("Pressure station has no positive cell volume.")
        return sum(pressure[index] * volumes[index] for index in indices) / weight
    return sum(pressure[index] for index in indices) / len(indices)


def _resolve_time_dir(case_dir: Path, time_name: str | None) -> Path:
    if time_name is None:
        time_name = latest_result_time(case_dir)
        if time_name is None:
            raise FileNotFoundError(
                "No solved time directory with a velocity field U was found."
            )
    if time_name in {"0", "0.orig"}:
        raise FileNotFoundError(
            f"Time directory '{time_name}' is the initial condition, not a solved result."
        )
    tdir = case_dir / time_name
    if not tdir.is_dir():
        raise FileNotFoundError(f"Time directory '{time_name}' does not exist.")
    return tdir


def _require_cell_count(
    values: list[Any],
    n_expected: int,
    *,
    field: str,
    time_name: str,
) -> list[Any]:
    """Expand a uniform one-entry field, or require a full nonuniform list."""
    if len(values) == 1:
        return values * n_expected
    if len(values) != n_expected:
        raise ValueError(
            f"{field} in time directory '{time_name}' has {len(values)} values; "
            f"expected {n_expected} or a uniform field."
        )
    return values
