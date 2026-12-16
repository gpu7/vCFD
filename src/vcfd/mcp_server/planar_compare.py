"""Planar Poiseuille comparison for a committed channel case."""

from __future__ import annotations

from pathlib import Path

from vcfd.analytics.poiseuille import (
    PlanarChannelParams,
    compare_planar_pressure_drop,
    compare_planar_velocity_profile,
    mean_velocity_from_kinematic_drop,
    planar_centerline_velocity,
)
from vcfd.mcp_server.case_spec import CaseSpec
from vcfd.mcp_server.field_sample import sample_planar_channel
from vcfd.mcp_server.responses import fail, ok


def compare_planar_channel(
    case_dir: Path,
    *,
    case_name: str,
    spec: CaseSpec,
    latest: str,
    sample_x_min: float | None,
    sample_x_max: float | None,
    validating: bool,
    openfoam_mode: str,
) -> dict:
    """Compare a planar channel. Unreadable fields return success false."""
    try:
        params, density_defaulted = _params_from_spec(spec)
        window = _sample_window(
            spec,
            params.length,
            sample_x_min=sample_x_min,
            sample_x_max=sample_x_max,
        )
        _require_mesh(spec)
    except ValueError as exc:
        return fail(str(exc))

    assert spec.cells is not None
    assert spec.x_m is not None
    assert spec.y_m is not None
    try:
        sample = sample_planar_channel(
            case_dir,
            n_x=spec.cells[0],
            n_y=spec.cells[1],
            n_z=spec.cells[2],
            x_bounds=spec.x_m,
            y_bounds=spec.y_m,
            sample_x_min=window[0],
            sample_x_max=window[1],
            time_name=latest,
        )
        profile = compare_planar_velocity_profile(
            params,
            sample["y"],
            sample["u_axial_mean_by_y"],
        )
        drop = compare_planar_pressure_drop(
            params,
            sample["delta_p_window_kinematic"],
            sample["window_dx"],
        )
    except (OSError, ValueError) as exc:
        return fail(
            f"Could not read solved fields for '{case_name}' at time {latest}: {exc}"
        )

    u_max_num = sample["u_max"]
    u_cl = planar_centerline_velocity(params)
    u_max_err = abs(u_max_num - u_cl) / max(abs(u_cl), 1e-12)
    dp_pct = 100.0 * drop["delta_p_rel_error"]
    driven = ""
    if params.pressure_driven:
        driven = " Mean velocity comes from the imposed pressure drop."
    summary = (
        f"Planar Poiseuille comparison for '{case_name}' at time {sample['time']}: "
        f"mean velocity {params.mean_velocity:.6g} m/s, "
        f"centerline {u_cl:.6g} m/s. "
        f"Numerical max velocity {u_max_num:.6g} m/s "
        f"({100 * u_max_err:.2f}% from centerline). "
        f"Pressure drop {drop['delta_p_sampled_pa']:.4g} Pa sampled, "
        f"{drop['delta_p_analytical_pa']:.4g} Pa analytical ({dp_pct:.3g}% relative). "
        f"Sampled x from {window[0]:.4g} to {window[1]:.4g} m. "
        f"Density {params.density:.6g} kg/m³.{driven}"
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
    if not profile["laminar_ok"]:
        warnings.append(
            "Reynolds number is above the typical laminar range. "
            "The planar Poiseuille profile may not apply."
        )
    data = {
        **profile,
        **drop,
        "sample": sample,
        "u_max_numerical": u_max_num,
        "u_max_rel_error": u_max_err,
        "geometry": "planar_channel",
        "pressure_driven": params.pressure_driven,
        "density": params.density,
        "sample_x_min": window[0],
        "sample_x_max": window[1],
        "validating": validating,
        "openfoam_mode": openfoam_mode,
    }
    return ok(summary, data=data, warnings=warnings)


def _params_from_spec(spec: CaseSpec) -> tuple[PlanarChannelParams, bool]:
    if spec.height_m is None or spec.height_m <= 0:
        raise ValueError("Planar case is missing a positive dimensions.height_m.")
    if spec.length_m is None or spec.length_m <= 0:
        raise ValueError("Planar case is missing a positive dimensions.length_m.")
    if spec.nu is None or spec.nu <= 0:
        raise ValueError("Planar case is missing a positive nu.")
    density_defaulted = spec.density is None
    density = 1.0 if spec.density is None else spec.density
    if density <= 0:
        raise ValueError("Density must be positive.")

    pressure_driven = False
    imposed: float | None = None
    if spec.u_in_present and spec.u_in_m_s is not None:
        mean = spec.u_in_m_s
    elif spec.p_in is not None:
        p_out = 0.0 if spec.p_out is None else spec.p_out
        imposed = spec.p_in - p_out
        mean = mean_velocity_from_kinematic_drop(
            height=spec.height_m,
            length=spec.length_m,
            nu=spec.nu,
            delta_p_kinematic=imposed,
        )
        pressure_driven = True
    else:
        raise ValueError(
            "Planar case needs U_in_m_s or analytic.p_in to choose the mean velocity."
        )
    params = PlanarChannelParams(
        height=spec.height_m,
        length=spec.length_m,
        kinematic_viscosity=spec.nu,
        density=density,
        mean_velocity=mean,
        pressure_driven=pressure_driven,
        imposed_delta_p_kinematic=imposed,
    )
    return params, density_defaulted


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


def _require_mesh(spec: CaseSpec) -> None:
    if spec.cells is None:
        raise ValueError("Planar case is missing mesh.cells.")
    if spec.x_m is None or spec.y_m is None:
        raise ValueError("Planar case is missing dimensions.x_m or dimensions.y_m.")
    n_x, n_y, n_z = spec.cells
    if n_x < 2 or n_y < 1 or n_z < 1:
        raise ValueError(
            f"mesh.cells {spec.cells} needs at least 2 x 1 x 1 cells."
        )
