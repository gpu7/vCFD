"""Compact machine-readable comparison record for archive bundles.

``compare_to_analytical`` still writes the full ``validation.json``, including
every per-cell point. That file can exceed the archive per-file cap on a 3D
pipe. This module writes ``validation_summary.json`` beside it: scalars,
analytical inputs, mass balance, and a radial profile of at most 50 bins.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from vcfd.mcp_server.case_spec import read_case_spec

SUMMARY_NAME = "validation_summary.json"
MAX_SUMMARY_BYTES = 20 * 1024
MAX_RADIAL_PROFILE_POINTS = 50
SCHEMA = "vcfd.validation_summary.v1"


def write_validation_summary(case_dir: Path, result: dict[str, Any]) -> Path | None:
    """Write ``<case>/validation_summary.json``. Return the path, or None on failure."""
    dest = case_dir / SUMMARY_NAME
    try:
        payload = build_validation_summary(case_dir, result)
        text = json.dumps(payload, indent=2) + "\n"
        encoded = text.encode("utf-8")
        if len(encoded) > MAX_SUMMARY_BYTES:
            payload["radial_profile"] = payload.get("radial_profile", [])[:10]
            payload.pop("summary", None)
            text = json.dumps(payload, indent=2) + "\n"
            encoded = text.encode("utf-8")
        if len(encoded) > MAX_SUMMARY_BYTES:
            payload["radial_profile"] = []
            text = json.dumps(payload, indent=2) + "\n"
        dest.write_text(text, encoding="utf-8")
    except (OSError, TypeError, ValueError):
        return None
    return dest


def build_validation_summary(case_dir: Path, result: dict[str, Any]) -> dict[str, Any]:
    """Return a compact summary dict. Does not write a file."""
    data = result.get("data") if isinstance(result.get("data"), dict) else {}
    spec = read_case_spec(case_dir)
    meta = _read_meta(case_dir)
    params = meta.get("parameters") if isinstance(meta.get("parameters"), dict) else {}
    inputs = _analytical_inputs(data, spec, params)
    profile = _radial_profile(data)
    n_points = _n_points(data)
    summary: dict[str, Any] = {
        "schema": SCHEMA,
        "case": case_dir.name,
        "time": _time_name(data),
        "geometry": data.get("geometry"),
        "reference": data.get("reference"),
        "success": bool(result.get("success")),
        "validating": data.get("validating"),
        "openfoam_mode": data.get("openfoam_mode"),
        "analytical_inputs": inputs,
        "u_max": _u_max_block(data),
        "dpdx": _dpdx_block(data, inputs),
        "pressure_drop": _pressure_drop_block(data),
        "mass_balance": {
            "inlet_phi": data.get("inlet_phi"),
            "outlet_phi": data.get("outlet_phi"),
            "rel_error": data.get("mass_balance_rel_error"),
        },
        "profile_errors": {
            "max_abs_error": data.get("max_abs_error"),
            "mean_abs_error": data.get("mean_abs_error"),
            "max_rel_error": data.get("max_rel_error"),
            "rel_error_normalization": data.get("rel_error_normalization"),
        },
        "n_points": n_points,
        "radial_profile": profile,
        "radial_profile_bins": len(profile),
    }
    spoken = result.get("summary")
    if isinstance(spoken, str) and spoken.strip():
        summary["summary"] = spoken.strip()
    if result.get("success") is False and isinstance(spoken, str):
        summary["error"] = spoken.strip()
    return summary


def _read_meta(case_dir: Path) -> dict[str, Any]:
    path = case_dir / "vcfd.json"
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _as_float(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def _analytical_inputs(data: dict[str, Any], spec: Any, params: dict[str, Any]) -> dict[str, Any]:
    radius = _as_float(data.get("radius_m"))
    if radius is None:
        radius = _as_float(spec.radius_m)
    if radius is None and spec.diameter_m is not None:
        radius = float(spec.diameter_m) / 2.0
    if radius is None:
        radius = _as_float(params.get("radius"))
    diameter = _as_float(data.get("diameter_m"))
    if diameter is None:
        diameter = _as_float(spec.diameter_m)
    if diameter is None and radius is not None:
        diameter = 2.0 * radius
    length = _as_float(spec.length_m)
    if length is None:
        length = _as_float(params.get("length"))
    rho = _as_float(data.get("density"))
    if rho is None:
        rho = _as_float(spec.density)
    if rho is None:
        rho = _as_float(params.get("density"))
    nu = _as_float(spec.nu)
    viscosity = _as_float(params.get("viscosity"))
    if nu is None and viscosity is not None and rho not in (None, 0.0):
        nu = viscosity / rho
    u_bulk = _as_float(data.get("u_bulk"))
    if u_bulk is None:
        u_bulk = _as_float(data.get("u_mean"))
    if u_bulk is None:
        u_bulk = _as_float(spec.u_in_m_s)
    if u_bulk is None:
        u_bulk = _as_float(params.get("bulk_velocity"))
    re = _as_float(data.get("re"))
    if re is None and None not in (rho, u_bulk, diameter, nu) and nu not in (None, 0.0):
        re = float(rho) * float(u_bulk) * float(diameter) / float(nu)
    return {
        "diameter_m": diameter,
        "radius_m": radius,
        "length_m": length,
        "nu": nu,
        "rho": rho,
        "u_bulk": u_bulk,
        "re": re,
    }


def _time_name(data: dict[str, Any]) -> Any:
    if data.get("time") is not None:
        return data["time"]
    sample = data.get("sample")
    if isinstance(sample, dict):
        return sample.get("time")
    return None


def _u_max_block(data: dict[str, Any]) -> dict[str, Any]:
    sampled = data.get("u_max_axis")
    if sampled is None:
        sampled = data.get("u_max_numerical")
    return {
        "sampled": sampled,
        "analytical": data.get("u_centerline_analytical"),
        "rel_error": data.get("u_max_rel_error"),
        "sample_x_min": data.get("sample_x_min"),
        "sample_x_max": data.get("sample_x_max"),
        "source": data.get("u_max_source"),
        "x": data.get("u_max_axis_x"),
    }


def _dpdx_block(data: dict[str, Any], inputs: dict[str, Any]) -> dict[str, Any]:
    sampled = _as_float(data.get("dpdx_sampled_pa_per_m"))
    analytical = _as_float(data.get("dpdx_analytical_pa_per_m"))
    rel = _as_float(data.get("dpdx_rel_error"))
    rho = _as_float(data.get("density")) or _as_float(inputs.get("rho")) or 1.0
    if sampled is None:
        kinematic = _as_float(data.get("dpdx_sampled_kinematic"))
        if kinematic is not None:
            sampled = kinematic * rho
    if analytical is None:
        kinematic = _as_float(data.get("dpdx_analytical_kinematic"))
        if kinematic is not None:
            analytical = kinematic * rho
    if rel is None and sampled is not None and analytical is not None:
        rel = abs(sampled - analytical) / max(abs(analytical), 1e-12)
    x_first = data.get("x_first")
    x_last = data.get("x_last")
    planes: list[Any] = []
    if data.get("reference") == "developed_gradient":
        planes = [7.0, 9.0]
    elif x_first is not None and x_last is not None:
        planes = [x_first, x_last]
    elif data.get("sample_x_min") is not None and data.get("sample_x_max") is not None:
        planes = [data.get("sample_x_min"), data.get("sample_x_max")]
    return {
        "sampled_pa_per_m": sampled,
        "analytical_pa_per_m": analytical,
        "rel_error": rel,
        "planes_m": planes,
        "x_first": x_first,
        "x_last": x_last,
        "pressure_source": data.get("pressure_source"),
    }


def _pressure_drop_block(data: dict[str, Any]) -> dict[str, Any]:
    return {
        "sampled_pa": data.get("delta_p_sampled_pa"),
        "analytical_pa": data.get("delta_p_analytical_pa"),
        "rel_error": data.get("delta_p_rel_error"),
    }


def _n_points(data: dict[str, Any]) -> int | None:
    points = data.get("points")
    if isinstance(points, list):
        return len(points)
    omitted = data.get("points_omitted")
    if isinstance(omitted, int):
        return omitted
    window = data.get("n_cells_window")
    if isinstance(window, int):
        return window
    sample = data.get("sample")
    if isinstance(sample, dict):
        radii = sample.get("radii")
        if isinstance(radii, list):
            return len(radii)
        y_values = sample.get("y")
        if isinstance(y_values, list):
            return len(y_values)
    return None


def _radial_profile(data: dict[str, Any]) -> list[dict[str, Any]]:
    bins = data.get("radial_bins")
    if isinstance(bins, list) and bins:
        rows = [_profile_row_from_bin(item) for item in bins if isinstance(item, dict)]
        rows = [row for row in rows if row is not None]
        if rows:
            return _cap_profile(rows)
    points = data.get("points")
    if isinstance(points, list) and points:
        return _bin_points(points)
    sample = data.get("sample")
    if isinstance(sample, dict):
        radii = sample.get("radii")
        speeds = sample.get("u_axial_mean_by_radius")
        if isinstance(radii, list) and isinstance(speeds, list) and len(radii) == len(speeds):
            rows = []
            for radius, speed in zip(radii, speeds, strict=True):
                r_value = _as_float(radius)
                u_value = _as_float(speed)
                if r_value is None or u_value is None:
                    continue
                rows.append({"r": r_value, "u": u_value, "n_cells": 1})
            return _cap_profile(rows)
        y_values = sample.get("y")
        u_values = sample.get("u_axial_mean_by_y")
        if isinstance(y_values, list) and isinstance(u_values, list) and len(y_values) == len(
            u_values
        ):
            rows = []
            for y_pos, speed in zip(y_values, u_values, strict=True):
                y_value = _as_float(y_pos)
                u_value = _as_float(speed)
                if y_value is None or u_value is None:
                    continue
                rows.append({"r": abs(y_value), "y": y_value, "u": u_value, "n_cells": 1})
            return _cap_profile(rows)
    return []


def _profile_row_from_bin(item: dict[str, Any]) -> dict[str, Any] | None:
    radius = _as_float(item.get("r_mean"))
    if radius is None:
        radius = _as_float(item.get("r"))
    speed = _as_float(item.get("u_mean"))
    if speed is None:
        speed = _as_float(item.get("u_numerical"))
    if radius is None or speed is None:
        return None
    row: dict[str, Any] = {"r": radius, "u": speed}
    analytical = _as_float(item.get("u_analytical"))
    if analytical is not None:
        row["u_analytical"] = analytical
    n_cells = item.get("n_cells")
    if isinstance(n_cells, int):
        row["n_cells"] = n_cells
    r_min = _as_float(item.get("r_min"))
    r_max = _as_float(item.get("r_max"))
    if r_min is not None:
        row["r_min"] = r_min
    if r_max is not None:
        row["r_max"] = r_max
    return row


def _point_radius(item: dict[str, Any]) -> float | None:
    radius = _as_float(item.get("r"))
    if radius is not None:
        return abs(radius)
    y_pos = _as_float(item.get("y"))
    if y_pos is not None:
        return abs(y_pos)
    return None


def _bin_points(points: list[Any]) -> list[dict[str, Any]]:
    samples: list[tuple[float, float, float | None]] = []
    for item in points:
        if not isinstance(item, dict):
            continue
        radius = _point_radius(item)
        speed = _as_float(item.get("u_numerical"))
        if speed is None:
            speed = _as_float(item.get("u"))
        if radius is None or speed is None:
            continue
        samples.append((radius, speed, _as_float(item.get("u_analytical"))))
    if not samples:
        return []
    if len(samples) <= MAX_RADIAL_PROFILE_POINTS:
        rows = []
        for radius, speed, analytical in sorted(samples, key=lambda row: row[0]):
            row: dict[str, Any] = {"r": radius, "u": speed, "n_cells": 1}
            if analytical is not None:
                row["u_analytical"] = analytical
            rows.append(row)
        return rows
    r_max = max(item[0] for item in samples)
    if r_max <= 0:
        r_max = 1.0
    buckets: list[list[tuple[float, float, float | None]]] = [
        [] for _ in range(MAX_RADIAL_PROFILE_POINTS)
    ]
    for sample in samples:
        index = int(sample[0] / r_max * MAX_RADIAL_PROFILE_POINTS)
        if index >= MAX_RADIAL_PROFILE_POINTS:
            index = MAX_RADIAL_PROFILE_POINTS - 1
        buckets[index].append(sample)
    rows: list[dict[str, Any]] = []
    width = r_max / MAX_RADIAL_PROFILE_POINTS
    for index, members in enumerate(buckets):
        if not members:
            continue
        n_cells = len(members)
        radius = sum(item[0] for item in members) / n_cells
        speed = sum(item[1] for item in members) / n_cells
        row = {
            "r": radius,
            "u": speed,
            "n_cells": n_cells,
            "r_min": index * width,
            "r_max": (index + 1) * width,
        }
        analytical_vals = [item[2] for item in members if item[2] is not None]
        if analytical_vals:
            row["u_analytical"] = sum(analytical_vals) / len(analytical_vals)
        rows.append(row)
    return rows


def _cap_profile(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if len(rows) <= MAX_RADIAL_PROFILE_POINTS:
        return rows
    as_points = [
        {
            "r": row.get("r"),
            "u_numerical": row.get("u"),
            "u_analytical": row.get("u_analytical"),
        }
        for row in rows
    ]
    return _bin_points(as_points)
