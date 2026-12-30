"""Read solved U and p so campaign records can store pressure drop and speed."""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

from vcfd.analytics.poiseuille import PipeParams, pressure_drop
from vcfd.mcp_server.field_sample import (
    latest_result_time,
    parse_scalar_internal_field,
    parse_vector_internal_field,
    sample_pipe_3d,
)

_PATCH_BLOCK = re.compile(
    r"boundaryField\s*\{(?P<body>.*)\}\s*(?://[^\n]*)?\s*$",
    re.DOTALL,
)
_UNIFORM_SCALAR = re.compile(
    r"value\s+uniform\s+([0-9.eE+-]+)\s*;",
)
_NONUNIFORM_SCALAR = re.compile(
    r"value\s+nonuniform\s+List<scalar>\s*(\d+)\s*\((.*?)\)\s*;",
    re.DOTALL,
)


def case_density(case_dir: Path) -> float:
    """Density for converting kinematic p to pascals. Default 1 kg/m^3."""
    path = case_dir / "case.yaml"
    if not path.is_file():
        return 1.0
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.split("#", 1)[0].strip()
        if line.startswith("density:"):
            try:
                value = float(line.split(":", 1)[1].strip())
            except ValueError:
                return 1.0
            return value if value > 0 else 1.0
        if line.startswith("density_kg_m3:"):
            try:
                value = float(line.split(":", 1)[1].strip())
            except ValueError:
                return 1.0
            return value if value > 0 else 1.0
    return 1.0


def _patch_bodies(text: str) -> dict[str, str]:
    match = _PATCH_BLOCK.search(text)
    if not match:
        return {}
    body = match.group("body")
    patches: dict[str, str] = {}
    current = None
    depth = 0
    buf: list[str] = []
    for line in body.splitlines():
        stripped = line.strip()
        if current is None:
            if stripped and not stripped.startswith("//"):
                name = stripped.split("{", 1)[0].strip()
                if name:
                    current = name
                    depth = stripped.count("{") - stripped.count("}")
                    buf = [line]
                    if depth <= 0 and "}" in stripped:
                        patches[current] = "\n".join(buf)
                        current = None
                        buf = []
            continue
        depth += stripped.count("{") - stripped.count("}")
        buf.append(line)
        if depth <= 0 and "}" in stripped:
            patches[current] = "\n".join(buf)
            current = None
            buf = []
    return patches


def patch_average_scalar(text: str, patch: str) -> float | None:
    """Average a scalar patch value. None if the patch has no stored values."""
    bodies = _patch_bodies(text)
    block = bodies.get(patch)
    if block is None:
        return None
    uniform = _UNIFORM_SCALAR.search(block)
    if uniform:
        return float(uniform.group(1))
    nonuniform = _NONUNIFORM_SCALAR.search(block)
    if not nonuniform:
        return None
    values = [float(token) for token in nonuniform.group(2).split() if token]
    if not values:
        return None
    return sum(values) / len(values)


def _outlet_patches(text: str) -> list[str]:
    return [name for name in _patch_bodies(text) if "outlet" in name.lower()]


def _inlet_patches(text: str) -> list[str]:
    return [name for name in _patch_bodies(text) if "inlet" in name.lower()]


_P_AVG = re.compile(
    r"surfaceFieldValue\s+(\S+)\s+write:\s*\n\s*areaAverage\([^)]+\)\s+of\s+p\s+=\s+([^\s]+)",
    re.IGNORECASE,
)
_BOUNDARY_PATCH = re.compile(
    r"([A-Za-z0-9_]+)\s*\{\s*type\s+\S+;\s*nFaces\s+(\d+);\s*startFace\s+(\d+);",
    re.DOTALL,
)


def parse_p_log(text: str) -> dict[str, float | None]:
    """Last inlet/outlet area-average p from surfaceFieldValue log lines."""
    found: dict[str, float] = {}
    for match in _P_AVG.finditer(text):
        try:
            found[match.group(1)] = float(match.group(2))
        except ValueError:
            continue
    inlet_vals = [value for name, value in found.items() if "inlet" in name.lower()]
    outlet_vals = [value for name, value in found.items() if "outlet" in name.lower()]
    inlet = sum(inlet_vals) / len(inlet_vals) if inlet_vals else None
    outlet = sum(outlet_vals) / len(outlet_vals) if outlet_vals else None
    delta = None if inlet is None or outlet is None else inlet - outlet
    return {"inlet_p": inlet, "outlet_p": outlet, "delta_p_kinematic": delta}


def _read_foam_labels(path: Path) -> list[int]:
    text = path.read_text(encoding="utf-8", errors="replace")
    match = re.search(r"(\d+)\s*\(", text)
    if not match:
        raise ValueError(f"Could not read labels from {path}")
    body = text[match.end() :]
    labels = [int(token) for token in re.findall(r"-?\d+", body)]
    count = int(match.group(1))
    if len(labels) < count:
        raise ValueError(f"{path.name} has {len(labels)} labels; header says {count}.")
    return labels[:count]


def patch_pressure_from_mesh(case_dir: Path, pressure: list[float], patch: str) -> float | None:
    """Mean owner-cell p on a patch. zeroGradient faces use the adjacent cell."""
    poly = case_dir / "constant" / "polyMesh"
    boundary_path = poly / "boundary"
    owner_path = poly / "owner"
    if not boundary_path.is_file() or not owner_path.is_file():
        return None
    try:
        owner = _read_foam_labels(owner_path)
    except (OSError, ValueError):
        return None
    text = boundary_path.read_text(encoding="utf-8", errors="replace")
    for name, n_faces, start in _BOUNDARY_PATCH.findall(text):
        if name != patch:
            continue
        values: list[float] = []
        for face in range(int(start), int(start) + int(n_faces)):
            if face >= len(owner):
                return None
            cell = owner[face]
            if cell < 0 or cell >= len(pressure):
                if len(pressure) == 1:
                    values.append(pressure[0])
                    continue
                return None
            values.append(pressure[cell])
        if not values:
            return None
        return sum(values) / len(values)
    return None


def _patch_pressure(
    case_dir: Path,
    p_text: str,
    pressure: list[float],
    patch: str,
) -> float | None:
    stored = patch_average_scalar(p_text, patch)
    if stored is not None:
        return stored
    return patch_pressure_from_mesh(case_dir, pressure, patch)


_PHI_SUM = re.compile(
    r"surfaceFieldValue\s+(\S+)\s+write:\s*\n\s*sum\([^)]+\)\s+of\s+phi\s+=\s+([^\s]+)",
    re.IGNORECASE,
)


def parse_phi_log(text: str) -> dict[str, float | None]:
    """Last inlet/outlet phi sums from surfaceFieldValue log lines."""
    found: dict[str, float] = {}
    for match in _PHI_SUM.finditer(text):
        try:
            found[match.group(1)] = float(match.group(2))
        except ValueError:
            continue
    inlet = _first_phi(found, ("inletPhi", "inMassFlow", "inletMassFlow"))
    left = _first_phi(found, ("outletLeftPhi",))
    right = _first_phi(found, ("outletRightPhi",))
    outlet = _first_phi(found, ("outletPhi", "outMassFlow", "outletMassFlow"))
    split_left = split_right = mass = None
    if left is not None and right is not None and abs(left) + abs(right) > 0:
        total = abs(left) + abs(right)
        split_left = abs(left) / total
        split_right = abs(right) / total
        if inlet is not None and abs(inlet) > 0:
            mass = abs(abs(inlet) - total) / abs(inlet)
    elif inlet is not None and outlet is not None and abs(inlet) > 0:
        mass = abs(abs(inlet) - abs(outlet)) / abs(inlet)
        left = outlet
    return {
        "flow_split_left": split_left,
        "flow_split_right": split_right,
        "mass_balance_rel": mass,
        "phi_inlet": inlet,
        "phi_outlet_left": left,
        "phi_outlet_right": right,
        "phi_outlet": outlet if outlet is not None else left,
    }


def _first_phi(found: dict[str, float], names: tuple[str, ...]) -> float | None:
    lowered = {key.lower(): value for key, value in found.items()}
    for name in names:
        if name in found:
            return found[name]
        value = lowered.get(name.lower())
        if value is not None:
            return value
    return None


def _yaml_scalar(text: str, key: str) -> float | None:
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if line.startswith(f"{key}:"):
            try:
                return float(line.split(":", 1)[1].strip())
            except ValueError:
                return None
    return None


def developed_pipe_pressure_drop(case_dir: Path, density: float) -> dict[str, Any]:
    """Fully developed pipe drop from the 80–90% axial window, scaled to length L.

    The inlet-to-outlet drop includes entrance development from the uniform
    inlet. Hagen–Poiseuille is the developed gradient over the pipe length.
    """
    empty = {
        "delta_p_developed_pa": None,
        "delta_p_developed_kinematic": None,
        "delta_p_analytical_pa": None,
        "delta_p_developed_rel_error": None,
        "developed_window_m": None,
    }
    yaml_path = case_dir / "case.yaml"
    if not yaml_path.is_file():
        return empty
    text = yaml_path.read_text(encoding="utf-8", errors="replace")
    if "circular_pipe_3d" not in text and "hagen_poiseuille" not in text:
        return empty
    length = _yaml_scalar(text, "length_m") or 10.0
    radius = _yaml_scalar(text, "radius_m") or 0.5
    nu = _yaml_scalar(text, "nu") or 0.01
    bulk = _yaml_scalar(text, "U_in_m_s") or 1.0
    window = (0.8 * length, 0.9 * length)
    try:
        sample = sample_pipe_3d(
            case_dir,
            radius=radius,
            sample_x_min=window[0],
            sample_x_max=window[1],
        )
    except (OSError, ValueError, FileNotFoundError):
        return empty
    window_dx = float(sample["window_dx"])
    if window_dx <= 0:
        return empty
    developed_kin = (float(sample["p_first"]) - float(sample["p_last"])) * (
        length / window_dx
    )
    developed_pa = density * developed_kin
    params = PipeParams(
        radius=radius,
        length=length,
        viscosity=nu * density,
        density=density,
        bulk_velocity=bulk,
    )
    analytical = pressure_drop(params)
    rel = abs(developed_pa - analytical) / max(abs(analytical), 1e-12)
    return {
        "delta_p_developed_pa": developed_pa,
        "delta_p_developed_kinematic": developed_kin,
        "delta_p_analytical_pa": analytical,
        "delta_p_developed_rel_error": rel,
        "developed_window_m": [window[0], window[1]],
    }


def extract_run_metrics(case_dir: Path) -> dict[str, Any]:
    """Inlet-to-outlet pressure drop and max / centerline speed from solved fields."""
    empty = {
        "delta_p_pa": None,
        "delta_p_kinematic": None,
        "delta_p_developed_pa": None,
        "delta_p_developed_kinematic": None,
        "delta_p_analytical_pa": None,
        "delta_p_developed_rel_error": None,
        "developed_window_m": None,
        "u_max_m_s": None,
        "u_centerline_m_s": None,
        "density_kg_m3": case_density(case_dir),
        "metrics_time": None,
        "flow_split_left": None,
        "flow_split_right": None,
        "mass_balance_rel": None,
    }
    time_name = latest_result_time(case_dir)
    if time_name is None:
        return empty
    u_path = case_dir / time_name / "U"
    p_path = case_dir / time_name / "p"
    if not u_path.is_file() or not p_path.is_file():
        return empty
    try:
        velocity = parse_vector_internal_field(u_path)
        pressure = parse_scalar_internal_field(p_path)
        p_text = p_path.read_text(encoding="utf-8", errors="replace")
    except (OSError, ValueError):
        return empty
    speeds = [math.sqrt(x * x + y * y + z * z) for x, y, z in velocity]
    u_max = max(speeds) if speeds else None
    u_centerline = _centerline_speed(case_dir, velocity, speeds)
    density = case_density(case_dir)
    inlet_names = _inlet_patches(p_text) or ["inlet"]
    outlet_names = _outlet_patches(p_text)
    inlet_vals = [
        value
        for name in inlet_names
        if (value := _patch_pressure(case_dir, p_text, pressure, name)) is not None
    ]
    outlet_vals = [
        value
        for name in outlet_names
        if (value := _patch_pressure(case_dir, p_text, pressure, name)) is not None
    ]
    delta_kin = None
    if inlet_vals and outlet_vals:
        delta_kin = (sum(inlet_vals) / len(inlet_vals)) - (
            sum(outlet_vals) / len(outlet_vals)
        )
    split = _flow_split(case_dir / time_name / "U")
    developed = developed_pipe_pressure_drop(case_dir, density)
    return {
        "delta_p_pa": None if delta_kin is None else density * delta_kin,
        "delta_p_kinematic": delta_kin,
        "delta_p_developed_pa": developed["delta_p_developed_pa"],
        "delta_p_developed_kinematic": developed["delta_p_developed_kinematic"],
        "delta_p_analytical_pa": developed["delta_p_analytical_pa"],
        "delta_p_developed_rel_error": developed["delta_p_developed_rel_error"],
        "developed_window_m": developed["developed_window_m"],
        "u_max_m_s": u_max,
        "u_centerline_m_s": u_centerline if u_centerline is not None else u_max,
        "density_kg_m3": density,
        "metrics_time": time_name,
        "flow_split_left": split["left"],
        "flow_split_right": split["right"],
        "mass_balance_rel": split["mass_balance_rel"],
    }


def _flow_split(u_path: Path) -> dict[str, float | None]:
    """Estimate daughter flow split from outlet patch speed averages."""
    empty = {"left": None, "right": None, "mass_balance_rel": None}
    if not u_path.is_file():
        return empty
    text = u_path.read_text(encoding="utf-8", errors="replace")
    left = _patch_mean_speed(text, "outletLeft")
    right = _patch_mean_speed(text, "outletRight")
    inlet = _patch_mean_speed(text, "inlet")
    if left is None or right is None:
        return empty
    total = left + right
    if total <= 0:
        return empty
    mass = None
    if inlet is not None and inlet > 0:
        # Speed averages are not fluxes; this is a coarse check until phi is logged.
        mass = abs((left + right) - inlet) / inlet
    return {"left": left / total, "right": right / total, "mass_balance_rel": mass}


def _patch_mean_speed(text: str, patch: str) -> float | None:
    bodies = _patch_bodies(text)
    block = bodies.get(patch)
    if block is None:
        return None
    uniform = re.search(
        r"value\s+uniform\s+\(\s*([^\)]+)\)\s*;",
        block,
    )
    if uniform:
        comps = [float(x) for x in uniform.group(1).split()]
        return math.sqrt(sum(c * c for c in comps[:3]))
    nonuniform = re.search(
        r"value\s+nonuniform\s+List<vector>\s*(\d+)\s*\((.*?)\)\s*;",
        block,
        re.DOTALL,
    )
    if not nonuniform:
        return None
    speeds = []
    for line in nonuniform.group(2).splitlines():
        parts = line.replace("(", " ").replace(")", " ").split()
        if len(parts) >= 3:
            x, y, z = float(parts[0]), float(parts[1]), float(parts[2])
            speeds.append(math.sqrt(x * x + y * y + z * z))
    if not speeds:
        return None
    return sum(speeds) / len(speeds)


def _centerline_speed(
    case_dir: Path,
    velocity: list[tuple[float, float, float]],
    speeds: list[float],
) -> float | None:
    """Max speed on the cells nearest the axis through the mesh bounding box."""
    if not speeds:
        return None
    try:
        from vcfd.mcp_server.polymesh import read_cell_centres_and_volumes

        centres, _volumes = read_cell_centres_and_volumes(
            case_dir / "constant" / "polyMesh"
        )
    except (OSError, ValueError, FileNotFoundError):
        return max(speeds)
    if len(centres) != len(velocity):
        return max(speeds)
    xs = [c[0] for c in centres]
    ys = [c[1] for c in centres]
    zs = [c[2] for c in centres]
    spans = (max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs))
    axis = spans.index(max(spans))
    origin = [
        0.5 * (min(xs) + max(xs)),
        0.5 * (min(ys) + max(ys)),
        0.5 * (min(zs) + max(zs)),
    ]
    radii = []
    for centre in centres:
        delta = [centre[i] - origin[i] for i in range(3)]
        delta[axis] = 0.0
        radii.append(math.sqrt(delta[0] ** 2 + delta[1] ** 2 + delta[2] ** 2))
    cutoff = sorted(radii)[max(0, len(radii) // 50)]
    near = [speed for speed, radius in zip(speeds, radii, strict=True) if radius <= cutoff]
    return max(near) if near else max(speeds)
