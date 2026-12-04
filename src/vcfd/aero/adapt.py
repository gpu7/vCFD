"""Build a ready-to-run aeroacoustic case from a template plus overrides."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from vcfd.aero.blockmesh import (
    scale_cylinder_blockmesh,
    write_side_mirror_blockmesh,
    write_tandem_blockmesh,
)
from vcfd.mcp_server.cases import create_case_from_template, read_meta, write_meta

AERO_TEMPLATES = ("cylinder_aeroacoustic", "tandem_cylinders", "side_mirror")
_LAMINAR_RE_WARN = 300.0
_CELL_WARN = 20000
_STEP_WARN = 2000

_REFERENCE: dict[str, dict[str, float]] = {
    "cylinder_aeroacoustic": {
        "diameter": 0.1,
        "freestream_velocity": 1.0,
        "reynolds_number": 150.0,
        "end_time": 0.2,
        "delta_t": 0.005,
        "observer_distance_diameters": 50.0,
    },
    "tandem_cylinders": {
        "diameter": 0.1,
        "freestream_velocity": 1.0,
        "reynolds_number": 150.0,
        "spacing_over_diameter": 4.0,
        "end_time": 0.2,
        "delta_t": 0.005,
        "observer_distance_diameters": 50.0,
    },
    "side_mirror": {
        "diameter": 0.1,
        "freestream_velocity": 1.0,
        "reynolds_number": 150.0,
        "end_time": 0.2,
        "delta_t": 0.005,
        "observer_distance_diameters": 50.0,
    },
}

_PATCH_NAMES = re.compile(r"^    ([A-Za-z]\w*)\s*$\n    \{", re.M)
_FIELD_PATCHES = re.compile(r"^    ([A-Za-z]\w*)\s*$", re.M)
_VERTEX = re.compile(r"^\s+\(([-+0-9.eE]+) ([-+0-9.eE]+) ([-+0-9.eE]+)\)", re.M)
_HEX = re.compile(r"hex \(([^)]+)\) \((\d+) (\d+) (\d+)\)")
_ARC = re.compile(r"^\s+arc (\d+) (\d+)", re.M)
_NUMBER = re.compile(r"[-+]?(?:\d+\.\d+|\d+)(?:[eE][-+]?\d+)?")
_OBSERVER_BLOCK = re.compile(
    r"observerPositions\s*\(\s*(?:\(\s*[-+0-9.eE]+\s+[-+0-9.eE]+\s+[-+0-9.eE]+\s*\)\s*)*\)",
    re.S,
)


def resolve_aero_params(template: str, overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    """Merge template defaults with overrides. Lengths are meters and seconds."""
    if template not in _REFERENCE:
        known = ", ".join(AERO_TEMPLATES)
        raise ValueError(f"Template '{template}' cannot be adapted. Use one of: {known}.")
    raw = dict(overrides or {})
    ref = _REFERENCE[template]
    diameter = _positive("diameter", raw.get("diameter", ref["diameter"]))
    velocity = _positive(
        "freestream_velocity", raw.get("freestream_velocity", ref["freestream_velocity"])
    )
    reynolds = _positive("reynolds_number", raw.get("reynolds_number", ref["reynolds_number"]))
    end_time = _positive("end_time", raw.get("end_time", ref["end_time"]))
    delta_t = _positive("delta_t", raw.get("delta_t", ref["delta_t"]))
    if delta_t >= end_time:
        raise ValueError("delta_t must be smaller than end_time.")
    distance = _positive(
        "observer_distance_diameters",
        raw.get("observer_distance_diameters", ref["observer_distance_diameters"]),
    )
    density = str(raw.get("mesh_density") or "coarse")
    if density not in {"coarse", "fine"}:
        raise ValueError("mesh_density must be 'coarse' or 'fine'.")

    spacing = None
    if template == "tandem_cylinders":
        spacing = _tandem_spacing(diameter, raw, ref)
    elif raw.get("spacing") is not None or raw.get("spacing_over_diameter") is not None:
        raise ValueError("spacing is only valid for template tandem_cylinders.")

    observers = _observers(template, diameter, spacing, distance)
    return {
        "template": template,
        "diameter": diameter,
        "freestream_velocity": velocity,
        "reynolds_number": reynolds,
        "kinematic_viscosity": velocity * diameter / reynolds,
        "end_time": end_time,
        "delta_t": delta_t,
        "observer_distance_diameters": distance,
        "mesh_density": density,
        "spacing": spacing,
        "spacing_over_diameter": None if spacing is None else spacing / diameter,
        "observers": observers,
    }


def adapt_case(
    cases_root: Path,
    templates_root: Path,
    name: str,
    template: str,
    overrides: dict[str, Any] | None = None,
    description: str = "",
) -> tuple[Path, dict[str, Any], list[str]]:
    """Copy a template and write the adapted mesh, boundary values, and Curle points."""
    params = resolve_aero_params(template, overrides)
    warnings = _param_warnings(params)
    dest = create_case_from_template(
        cases_root,
        templates_root,
        name,
        template,
        description=description,
    )
    _write_mesh(dest, templates_root, params)
    _write_velocity(dest / "0" / "U", params["freestream_velocity"])
    _write_viscosity(dest / "constant" / "transportProperties", params["kinematic_viscosity"])
    _write_control(
        dest / "system" / "controlDict",
        params["end_time"],
        params["delta_t"],
        params["observers"],
    )
    meta = read_meta(dest)
    physics = dict(meta.get("physics") or {})
    physics.update(
        {
            "diameter_m": params["diameter"],
            "freestream_velocity_m_s": params["freestream_velocity"],
            "reynolds_number": params["reynolds_number"],
            "kinematic_viscosity": params["kinematic_viscosity"],
            "mesh_tier": params["mesh_density"],
            "observer_distance_diameters": params["observer_distance_diameters"],
            "acoustics": physics.get("acoustics", "curle"),
        }
    )
    if params["spacing"] is not None:
        physics["spacing_m"] = params["spacing"]
        physics["spacing_over_diameter"] = params["spacing_over_diameter"]
    meta["physics"] = physics
    meta["parameters"] = {
        key: value for key, value in params.items() if key != "observers"
    }
    meta["parameters"]["observers"] = params["observers"]
    write_meta(dest, meta)
    return dest, params, warnings


def validate_setup(case_dir: Path) -> dict[str, Any]:
    """Check dictionaries and Curle placement before a solver launch."""
    errors: list[str] = []
    warnings: list[str] = []
    required = [
        case_dir / "0" / "U",
        case_dir / "0" / "p",
        case_dir / "system" / "blockMeshDict",
        case_dir / "system" / "controlDict",
        case_dir / "system" / "fvSchemes",
        case_dir / "system" / "fvSolution",
        case_dir / "constant" / "transportProperties",
    ]
    for path in required:
        if not path.is_file():
            errors.append(f"Missing {path.name}.")
    if errors:
        return _report(False, errors, warnings, None, None, [], False)

    mesh_text = (case_dir / "system" / "blockMeshDict").read_text(encoding="utf-8")
    control = (case_dir / "system" / "controlDict").read_text(encoding="utf-8")
    velocity = (case_dir / "0" / "U").read_text(encoding="utf-8")
    pressure = (case_dir / "0" / "p").read_text(encoding="utf-8")

    vertices = [(float(x), float(y), float(z)) for x, y, z in _VERTEX.findall(mesh_text)]
    if len(vertices) < 8:
        errors.append("blockMeshDict has no vertex list.")
    n_verts = len(vertices)
    cells = 0
    for raw, nx, ny, nz in _HEX.findall(mesh_text):
        ids = [int(part) for part in raw.split()]
        cells += int(nx) * int(ny) * int(nz)
        if len(ids) != 8 or any(i < 0 or i >= n_verts for i in ids):
            errors.append("A hex block cites a missing vertex.")
            break
    for a, b in _ARC.findall(mesh_text):
        if int(a) >= n_verts or int(b) >= n_verts:
            errors.append("An arc cites a missing vertex.")
            break

    mesh_patches = set(_PATCH_NAMES.findall(mesh_text))
    u_patches = set(_FIELD_PATCHES.findall(velocity))
    p_patches = set(_FIELD_PATCHES.findall(pressure))
    if mesh_patches and mesh_patches != u_patches:
        errors.append("0/U patches do not match blockMeshDict.")
    if mesh_patches and mesh_patches != p_patches:
        errors.append("0/p patches do not match blockMeshDict.")

    end_time, delta_t = _control_numbers(control)
    if end_time is None or delta_t is None or end_time <= 0 or delta_t <= 0:
        errors.append("endTime and deltaT must be positive.")
    elif delta_t >= end_time:
        errors.append("deltaT must be smaller than endTime.")
    elif end_time / delta_t > _STEP_WARN:
        warnings.append(
            f"The run is about {end_time / delta_t:.0f} steps. "
            "Pass a longer start_solver timeout_sec if you keep this window."
        )

    box = _xy_box(vertices) if vertices else None
    observers = _parse_observers(control)
    if box is not None:
        xmin, xmax, ymin, ymax = box
        for point in observers:
            x, y, _z = point
            if xmin <= x <= xmax and ymin <= y <= ymax:
                errors.append(
                    f"Curle observer ({x:.4g}, {y:.4g}) lies inside the mesh. "
                    "Move it outside the far field."
                )
    if cells > _CELL_WARN:
        warnings.append(f"Estimated mesh is {cells} cells. Prefer coarse for a short demo.")

    meshed = (case_dir / "constant" / "polyMesh" / "points").is_file()
    if not meshed:
        warnings.append("Mesh is not generated yet. Run generate_mesh, then check_mesh.")

    return _report(not errors, errors, warnings, cells or None, box, observers, meshed)


def summary_for(params: dict[str, Any], warnings: list[str]) -> str:
    """Speakable one-paragraph description of an adapted case."""
    text = (
        f"Adapted {params['template']}. "
        f"Freestream {params['freestream_velocity']:.4g} m/s, "
        f"diameter {params['diameter']:.4g} m, "
        f"Reynolds number {params['reynolds_number']:.4g}, "
        f"kinematic viscosity {params['kinematic_viscosity']:.4g} m^2/s. "
        f"Observers at {params['observer_distance_diameters']:.4g} diameters. "
        f"Mesh {params['mesh_density']}. "
        f"End time {params['end_time']:.4g} s. "
        "Next: validate_setup, generate_mesh, check_mesh, then start_solver."
    )
    if params.get("spacing") is not None:
        text = text.replace(
            "Next:",
            f"Center spacing {params['spacing']:.4g} m. Next:",
        )
    if warnings:
        text += " " + " ".join(warnings)
    return text


def _tandem_spacing(diameter: float, raw: dict[str, Any], ref: dict[str, float]) -> float:
    spacing = raw.get("spacing")
    ratio = raw.get("spacing_over_diameter")
    if spacing is not None and ratio is not None:
        expected = float(ratio) * diameter
        if abs(float(spacing) - expected) > 1e-6 * max(abs(expected), 1.0):
            raise ValueError("spacing and spacing_over_diameter disagree.")
    if ratio is not None:
        spacing = float(ratio) * diameter
    elif spacing is None:
        spacing = ref["spacing_over_diameter"] * diameter
    spacing_value = _positive("spacing", spacing)
    if spacing_value < 3.0 * diameter:
        raise ValueError("Tandem spacing must be at least 3 diameters.")
    return spacing_value


def _observers(
    template: str, diameter: float, spacing: float | None, distance_diameters: float
) -> list[list[float]]:
    reach = distance_diameters * diameter
    z = 0.005
    if template == "side_mirror":
        points = [(0.0, reach, z), (reach, 0.0, z), (-reach, 0.0, z)]
    elif template == "tandem_cylinders":
        mid = 0.0 if spacing is None else spacing / 2.0
        points = [
            (mid, reach, z),
            (mid, -reach, z),
            (mid + reach, 0.0, z),
            (mid - reach, 0.0, z),
        ]
    else:
        points = [(0.0, reach, z), (0.0, -reach, z), (reach, 0.0, z), (-reach, 0.0, z)]
    return [[x, y, z_] for x, y, z_ in points]


def _param_warnings(params: dict[str, Any]) -> list[str]:
    warnings = []
    if params["reynolds_number"] > _LAMINAR_RE_WARN:
        warnings.append(
            f"Reynolds number {params['reynolds_number']:.4g} is above the laminar "
            "range of these templates."
        )
    steps = params["end_time"] / params["delta_t"]
    if steps > _STEP_WARN:
        warnings.append(
            f"About {steps:.0f} time steps. Raise start_solver timeout_sec for this window."
        )
    return warnings


def _write_mesh(case_dir: Path, templates_root: Path, params: dict[str, Any]) -> None:
    template = params["template"]
    fine = params["mesh_density"] == "fine"
    if template == "cylinder_aeroacoustic":
        source = templates_root / template / "system" / "blockMeshDict"
        text = scale_cylinder_blockmesh(
            source.read_text(encoding="utf-8"),
            params["diameter"] / _REFERENCE[template]["diameter"],
            fine=fine,
        )
    elif template == "tandem_cylinders":
        text = write_tandem_blockmesh(params["diameter"], params["spacing"], fine=fine)
    else:
        text = write_side_mirror_blockmesh(params["diameter"], fine=fine)
    (case_dir / "system" / "blockMeshDict").write_text(text, encoding="utf-8")


def _write_velocity(path: Path, velocity: float) -> None:
    speed = _num(velocity)
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"\([-+0-9.eE]+ 0 0\)", f"({speed} 0 0)", text)
    path.write_text(text, encoding="utf-8")


def _write_viscosity(path: Path, nu: float) -> None:
    text = path.read_text(encoding="utf-8")
    updated, count = re.subn(
        r"(nu\s+\[[^\]]+\]\s+)[-+0-9.eE]+",
        rf"\g<1>{_num(nu)}",
        text,
        count=1,
    )
    if count != 1:
        raise ValueError("transportProperties has no nu entry.")
    path.write_text(updated, encoding="utf-8")


def _write_control(
    path: Path,
    end_time: float,
    delta_t: float,
    observers: list[list[float]],
) -> None:
    text = path.read_text(encoding="utf-8")
    text, end_count = re.subn(
        r"(endTime\s+)[-+0-9.eE]+", rf"\g<1>{_num(end_time)}", text, count=1
    )
    text, dt_count = re.subn(
        r"(deltaT\s+)[-+0-9.eE]+", rf"\g<1>{_num(delta_t)}", text, count=1
    )
    if end_count != 1 or dt_count != 1:
        raise ValueError("controlDict is missing endTime or deltaT.")
    body = "\n".join(f"            ({_num(x)} {_num(y)} {_num(z)})" for x, y, z in observers)
    replacement = f"observerPositions\n        (\n{body}\n        )"
    text, obs_count = _OBSERVER_BLOCK.subn(replacement, text, count=1)
    if obs_count != 1:
        raise ValueError("controlDict is missing observerPositions.")
    path.write_text(text, encoding="utf-8")


def _positive(name: str, value: Any) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a positive number.") from exc
    if number <= 0:
        raise ValueError(f"{name} must be a positive number.")
    return number


def _num(value: float) -> str:
    return f"{value:.8g}"


def _control_numbers(text: str) -> tuple[float | None, float | None]:
    end = re.search(r"endTime\s+([-+0-9.eE]+)", text)
    step = re.search(r"deltaT\s+([-+0-9.eE]+)", text)
    return (
        float(end.group(1)) if end else None,
        float(step.group(1)) if step else None,
    )


def _parse_observers(text: str) -> list[list[float]]:
    match = _OBSERVER_BLOCK.search(text)
    if not match:
        return []
    points = []
    for line in match.group(0).splitlines():
        nums = [float(item) for item in _NUMBER.findall(line)]
        if len(nums) >= 3:
            points.append(nums[:3])
    return points


def _xy_box(
    vertices: list[tuple[float, float, float]],
) -> tuple[float, float, float, float]:
    xs = [v[0] for v in vertices]
    ys = [v[1] for v in vertices]
    return min(xs), max(xs), min(ys), max(ys)


def _report(
    ok: bool,
    errors: list[str],
    warnings: list[str],
    cells: int | None,
    box: tuple[float, float, float, float] | None,
    observers: list[list[float]],
    meshed: bool,
) -> dict[str, Any]:
    bbox = None
    if box is not None:
        bbox = {"xmin": box[0], "xmax": box[1], "ymin": box[2], "ymax": box[3]}
    return {
        "ok": ok,
        "errors": errors,
        "warnings": warnings,
        "cells_estimated": cells,
        "bounding_box": bbox,
        "observers": observers,
        "meshed": meshed,
    }


def load_override_file(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Adaptation config must be a JSON object.")
    return data
