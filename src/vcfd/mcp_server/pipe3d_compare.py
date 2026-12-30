"""Hagen–Poiseuille comparison for a full 3D circular pipe."""

from __future__ import annotations

import re
from pathlib import Path

from vcfd.analytics.poiseuille import (
    PipeParams,
    axial_velocity,
    centerline_velocity,
    compare_pressure_drop,
    compare_velocity_profile,
)
from vcfd.mcp_server.case_spec import CaseSpec
from vcfd.mcp_server.field_sample import plane_pressure_band, sample_pipe_3d
from vcfd.mcp_server.responses import fail, ok
from vcfd.mcp_server.sets_xy import max_axial_velocity, parse_sets_xy

_NUMBER = re.compile(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?")
_PLANE7_NAMES = ("pPlane7", "plane7")
_PLANE9_NAMES = ("pPlane9", "plane9")
DEVELOPED_PLANES_M = (7.0, 9.0)


def compare_circular_pipe_3d(
    case_dir: Path,
    *,
    case_name: str,
    spec: CaseSpec,
    latest: str,
    sample_x_min: float | None,
    sample_x_max: float | None,
    validating: bool,
    openfoam_mode: str,
    reference: str | None = None,
) -> dict:
    """Compare a 3D circular pipe. Unreadable fields return success false."""
    mode = (reference or "").strip() or None
    if mode not in {None, "developed_gradient"}:
        return fail(
            "Unknown compare_to_analytical reference. "
            "Leave it unset, or pass reference='developed_gradient'."
        )
    try:
        params, nu, density_defaulted = _params_from_spec(spec)
        if mode == "developed_gradient":
            window = DEVELOPED_PLANES_M
        else:
            window = _sample_window(
                spec,
                params.length,
                sample_x_min=sample_x_min,
                sample_x_max=sample_x_max,
            )
    except ValueError as exc:
        return fail(str(exc))

    try:
        sample = sample_pipe_3d(
            case_dir,
            radius=params.radius,
            sample_x_min=window[0],
            sample_x_max=window[1],
            time_name=latest,
        )
        profile = compare_velocity_profile(
            params,
            sample["radii"],
            sample["u_axial"],
        )
        delta_p_kin = (
            (sample["p_first"] - sample["p_last"]) * params.length / sample["window_dx"]
        )
        drop = compare_pressure_drop(params, delta_p_kin)
    except (OSError, ValueError) as exc:
        return fail(
            f"Could not read solved fields for '{case_name}' at time {latest}: {exc}"
        )

    developed: dict | None = None
    if mode == "developed_gradient":
        try:
            developed = _developed_gradient_sample(
                case_dir,
                latest=latest,
                params=params,
                sample=sample,
            )
        except (OSError, ValueError) as exc:
            return fail(
                f"Could not read developed-gradient samples for '{case_name}' "
                f"at time {latest}: {exc}"
            )
        drop = compare_pressure_drop(params, developed["delta_p_kinematic_over_length"])
        sample = {**sample, **developed["sample_overrides"]}

    u_max_num = sample["u_max"]
    u_cl = centerline_velocity(params)
    u_max_err = abs(u_max_num - u_cl) / max(abs(u_cl), 1e-12)
    dp_pct = 100.0 * drop["delta_p_rel_error"]
    dpdx_sampled = (sample["p_last"] - sample["p_first"]) / sample["window_dx"]
    dpdx_analytical = -8.0 * nu * params.bulk_velocity / (params.radius**2)
    radial_bins = []
    for item in sample["radial_bins"]:
        r_mean = min(float(item["r_mean"]), params.radius)
        radial_bins.append({**item, "u_analytical": axial_velocity(params, r_mean)})
    summary = (
        f"Hagen–Poiseuille comparison for '{case_name}' at time {sample['time']}: "
        f"mean velocity {params.bulk_velocity:.6g} m/s, "
        f"centerline {u_cl:.6g} m/s (2 x mean). "
        f"Numerical max velocity {u_max_num:.6g} m/s "
        f"({100 * u_max_err:.2f}% from centerline). "
        f"Pressure drop {drop['delta_p_sampled_pa']:.4g} Pa sampled, "
        f"{drop['delta_p_analytical_pa']:.4g} Pa analytical ({dp_pct:.3g}% relative). "
        f"Sampled x from {window[0]:.4g} to {window[1]:.4g} m. "
        f"Density {params.density:.6g} kg/m³."
    )
    if developed is not None:
        axis_txt = (
            f" Axis Umax {developed['u_max_axis']:.6g} m/s "
            f"(max Ux on the axis sample in x = {DEVELOPED_PLANES_M[0]:.4g}"
            f"–{DEVELOPED_PLANES_M[1]:.4g} m"
            + (
                f" at x = {developed['u_max_axis_x']:.4g} m"
                if developed.get("u_max_axis_x") is not None
                else ""
            )
            + ")."
            if developed.get("u_max_axis") is not None
            else " Axis sample was not available."
        )
        summary = (
            f"Hagen–Poiseuille developed-gradient comparison for '{case_name}' "
            f"at time {sample['time']}: "
            f"axis or window Umax {u_max_num:.6g} m/s versus centerline "
            f"{u_cl:.6g} m/s ({100 * u_max_err:.2f}%). "
            f"Developed dp/dx {developed['dpdx_sampled_pa_per_m']:.4g} Pa/m sampled, "
            f"{developed['dpdx_analytical_pa_per_m']:.4g} Pa/m analytical "
            f"({100.0 * developed['dpdx_rel_error']:.3g}% relative) from "
            f"{developed['pressure_source']} at x = {developed['x_first']:.4g} m "
            f"and {developed['x_last']:.4g} m."
            f"{axis_txt} Density {params.density:.6g} kg/m³."
        )
    warnings: list[str] = []
    if not validating:
        summary = "Mock OpenFOAM result is non-validating. " + summary
        warnings.append("OpenFOAM mode is mock, so this comparison is non-validating.")
    if density_defaulted:
        warnings.append(
            "No density in case.yaml. Kinematic pressure is reported in pascals "
            "at density 1 kg/m³."
        )
    if not sample["pressure_average_weighted"]:
        warnings.append(
            "Cell volumes were not available, so the cross-section pressure "
            "means are unweighted."
        )
    if not profile["laminar_ok"]:
        warnings.append(
            "Reynolds number is above the typical laminar range. "
            "The Hagen–Poiseuille profile may not apply."
        )
    diameter = spec.diameter_m if spec.diameter_m is not None else 2.0 * params.radius
    data = {
        **profile,
        **drop,
        "geometry": "circular_pipe_3d",
        "radius_m": params.radius,
        "diameter_m": diameter,
        "u_max_numerical": u_max_num,
        "u_max_rel_error": u_max_err,
        "radial_bins": radial_bins,
        "dpdx_sampled_kinematic": dpdx_sampled,
        "dpdx_analytical_kinematic": dpdx_analytical,
        "sample_x_min": window[0],
        "sample_x_max": window[1],
        "x_first": sample["x_first"],
        "x_last": sample["x_last"],
        "window_dx": sample["window_dx"],
        "n_cells": sample["n_cells"],
        "n_cells_window": sample["n_cells_window"],
        "cell_centres_source": sample["cell_centres_source"],
        "pressure_average_weighted": sample["pressure_average_weighted"],
        "density": params.density,
        "time": sample["time"],
        "validating": validating,
        "openfoam_mode": openfoam_mode,
        "reference": mode or "window",
    }
    if developed is not None:
        data.update(
            {
                "dpdx_sampled_pa_per_m": developed["dpdx_sampled_pa_per_m"],
                "dpdx_analytical_pa_per_m": developed["dpdx_analytical_pa_per_m"],
                "dpdx_rel_error": developed["dpdx_rel_error"],
                "pressure_source": developed["pressure_source"],
                "u_max_axis": developed.get("u_max_axis"),
                "u_max_axis_x": developed.get("u_max_axis_x"),
                "u_max_source": developed["u_max_source"],
                "p_plane_first": developed["p_first"],
                "p_plane_last": developed["p_last"],
            }
        )
        if developed.get("u_max_axis") is None:
            warnings.append(
                "Axis sample postProcessing was missing, so Umax is the window maximum."
            )
        if developed["pressure_source"] != "postProcessing":
            warnings.append(
                "Plane-average postProcessing was missing, so developed dp/dx "
                "uses cell-band pressure averages."
            )
    return ok(summary, data=data, warnings=warnings)


def _params_from_spec(spec: CaseSpec) -> tuple[PipeParams, float, bool]:
    radius = spec.radius_m
    if (radius is None or radius <= 0) and spec.diameter_m is not None and spec.diameter_m > 0:
        radius = spec.diameter_m / 2.0
    if radius is None or radius <= 0:
        raise ValueError("3D pipe is missing a positive dimensions.radius_m.")
    if spec.length_m is None or spec.length_m <= 0:
        raise ValueError("3D pipe is missing a positive dimensions.length_m.")
    if spec.nu is None or spec.nu <= 0:
        raise ValueError("3D pipe is missing a positive nu.")
    if spec.u_in_m_s is None or spec.u_in_m_s <= 0:
        raise ValueError("3D pipe is missing a positive U_in_m_s.")
    density_defaulted = spec.density is None
    density = 1.0 if spec.density is None else spec.density
    if density <= 0:
        raise ValueError("Density must be positive.")
    params = PipeParams(
        radius=radius,
        length=spec.length_m,
        viscosity=density * spec.nu,
        density=density,
        bulk_velocity=spec.u_in_m_s,
    )
    return params, spec.nu, density_defaulted


def _sample_window(
    spec: CaseSpec,
    length: float,
    *,
    sample_x_min: float | None,
    sample_x_max: float | None,
) -> tuple[float, float]:
    if sample_x_min is not None or sample_x_max is not None:
        if sample_x_min is None or sample_x_max is None:
            raise ValueError("Pass both sample_x_min and sample_x_max.")
        window = (float(sample_x_min), float(sample_x_max))
    elif spec.sample_x_m is not None:
        window = spec.sample_x_m
    else:
        window = (0.8 * length, 0.9 * length)
    if window[1] <= window[0]:
        raise ValueError("Sample window max must be greater than min.")
    return window


def _developed_gradient_sample(
    case_dir: Path,
    *,
    latest: str,
    params: PipeParams,
    sample: dict,
) -> dict:
    """dp/dx from x=7 and x=9 plane averages, with cell-band fallback."""
    p_first, x_first, source_first = _plane_pressure(
        case_dir, latest=latest, names=_PLANE7_NAMES, x_target=DEVELOPED_PLANES_M[0]
    )
    p_last, x_last, source_last = _plane_pressure(
        case_dir, latest=latest, names=_PLANE9_NAMES, x_target=DEVELOPED_PLANES_M[1]
    )
    window_dx = x_last - x_first
    if window_dx <= 0:
        raise ValueError("Developed-gradient planes have no positive axial span.")
    source = (
        "postProcessing"
        if source_first == "postProcessing" and source_last == "postProcessing"
        else "cell_band"
    )
    dpdx_kin = (p_last - p_first) / window_dx
    dpdx_pa = params.density * dpdx_kin
    diameter = 2.0 * params.radius
    analytical_mag = 32.0 * params.viscosity * params.bulk_velocity / (diameter**2)
    analytical_pa = -analytical_mag
    rel = abs(dpdx_pa - analytical_pa) / max(abs(analytical_pa), 1e-12)
    axis = _axis_umax(
        case_dir,
        latest=latest,
        x_min=DEVELOPED_PLANES_M[0],
        x_max=DEVELOPED_PLANES_M[1],
    )
    axis_umax = axis[0] if axis is not None else None
    u_max = axis_umax if axis_umax is not None else sample["u_max"]
    return {
        "p_first": p_first,
        "p_last": p_last,
        "x_first": x_first,
        "x_last": x_last,
        "pressure_source": source,
        "dpdx_sampled_pa_per_m": dpdx_pa,
        "dpdx_analytical_pa_per_m": analytical_pa,
        "dpdx_rel_error": rel,
        "delta_p_kinematic_over_length": (p_first - p_last) * params.length / window_dx,
        "u_max_axis": axis_umax,
        "u_max_axis_x": axis[1] if axis is not None else None,
        "u_max_source": "axis_sample" if axis_umax is not None else "window",
        "sample_overrides": {
            "p_first": p_first,
            "p_last": p_last,
            "x_first": x_first,
            "x_last": x_last,
            "window_dx": window_dx,
            "u_max": u_max,
        },
    }


def _plane_pressure(
    case_dir: Path,
    *,
    latest: str,
    names: tuple[str, ...],
    x_target: float,
) -> tuple[float, float, str]:
    posted = _postprocessing_plane_average(case_dir, names=names, latest=latest)
    if posted is not None:
        return posted, x_target, "postProcessing"
    band = plane_pressure_band(case_dir, x_target=x_target, time_name=latest)
    return float(band["p"]), float(band["x_station"]), "cell_band"


def _postprocessing_plane_average(
    case_dir: Path,
    *,
    names: tuple[str, ...],
    latest: str,
) -> float | None:
    root = case_dir / "postProcessing"
    if not root.is_dir():
        return None
    for name in names:
        folder = root / name
        if not folder.is_dir():
            continue
        candidates = sorted(folder.rglob("surfaceFieldValue.dat"))
        preferred = [path for path in candidates if path.parent.name == latest]
        for path in preferred or candidates:
            value = _last_dat_scalar(path.read_text(encoding="utf-8", errors="replace"))
            if value is not None:
                return value
    return None


def _axis_umax(
    case_dir: Path,
    *,
    latest: str,
    x_min: float,
    x_max: float,
) -> tuple[float, float] | None:
    """Max axis Ux in the developed window. Never uses the pressure column."""
    root = case_dir / "postProcessing"
    if not root.is_dir():
        return None
    files = [
        path
        for path in root.rglob("*")
        if path.is_file()
        and path.suffix.lower() == ".xy"
        and path.name.lower().startswith("axis")
        and "u" in path.name.lower()
    ]
    preferred = [path for path in files if path.parent.name == latest]
    chosen = preferred or _latest_time_files(files)
    best: tuple[float, float] | None = None
    for path in chosen:
        rows = parse_sets_xy(path)
        found = max_axial_velocity(rows, x_min=x_min, x_max=x_max)
        if found is None:
            continue
        if best is None or found[0] > best[0]:
            best = found
    return best


def _latest_time_files(files: list[Path]) -> list[Path]:
    timed: list[tuple[float, Path]] = []
    untimed: list[Path] = []
    for path in files:
        try:
            timed.append((float(path.parent.name), path))
        except ValueError:
            untimed.append(path)
    if not timed:
        return untimed or files
    latest = max(item[0] for item in timed)
    return [path for time_value, path in timed if time_value == latest]


def _last_dat_scalar(text: str) -> float | None:
    last: float | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        numbers = _NUMBER.findall(line)
        if len(numbers) < 2:
            continue
        try:
            last = float(numbers[-1])
        except ValueError:
            continue
    return last
