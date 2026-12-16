"""Analytical Hagen–Poiseuille relations for laminar pipe flow validation."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class PipeParams:
    """Pipe geometry and fluid properties (SI units)."""

    radius: float  # m
    length: float  # m
    viscosity: float  # Pa·s (dynamic)
    density: float  # kg/m³
    bulk_velocity: float  # m/s mean axial velocity


def reynolds_number(p: PipeParams) -> float:
    diameter = 2.0 * p.radius
    return p.density * p.bulk_velocity * diameter / p.viscosity


def pressure_drop(p: PipeParams) -> float:
    """Δp for fully developed laminar pipe flow [Pa].

    Equivalent forms, with Q = U_bulk * π * R² and D = 2R:

    Δp = 32 μ L U_bulk / D² = 8 μ L U_bulk / R² = 8 μ L Q / (π R⁴).
    """
    diameter = 2.0 * p.radius
    return 32.0 * p.viscosity * p.length * p.bulk_velocity / (diameter**2)


def centerline_velocity(p: PipeParams) -> float:
    """Maximum (centerline) velocity = 2 * bulk for laminar Poiseuille."""
    return 2.0 * p.bulk_velocity


def axial_velocity(p: PipeParams, r: float) -> float:
    """u_z(r) for pressure-driven Hagen–Poiseuille flow with given bulk velocity."""
    if r < 0 or r > p.radius + 1e-15:
        raise ValueError(f"Radius r={r} outside pipe [0, R={p.radius}].")
    # u(r) = 2 U_bulk (1 - (r/R)^2)
    return 2.0 * p.bulk_velocity * (1.0 - (r / p.radius) ** 2)


def compare_velocity_profile(
    p: PipeParams,
    radii: list[float],
    numerical_u: list[float],
) -> dict:
    """Compare numerical axial velocities to the analytical profile.

    ``rel_error`` at each radius is ``|u_numerical - u_analytical| / u_centerline``,
    where ``u_centerline`` is ``2 * U_bulk``. The local analytical speed is not
    the denominator: it is zero at the wall, so a tiny absolute error there
    would otherwise dominate ``max_rel_error``.
    """
    if len(radii) != len(numerical_u):
        raise ValueError("radii and numerical_u must have the same length.")
    if not radii:
        raise ValueError("Need at least one sample point.")

    u_max_an = centerline_velocity(p)
    # Only a zero-flow pipe hits this floor. Wall points use the centerline scale.
    u_scale = max(abs(u_max_an), 1e-12)
    errors: list[dict] = []
    abs_errors: list[float] = []
    for r, u_num in zip(radii, numerical_u, strict=True):
        u_an = axial_velocity(p, r)
        err = abs(u_num - u_an)
        rel = err / u_scale
        abs_errors.append(err)
        errors.append(
            {
                "r": r,
                "u_numerical": u_num,
                "u_analytical": u_an,
                "abs_error": err,
                "rel_error": rel,
            }
        )

    max_abs = max(abs_errors)
    mean_abs = sum(abs_errors) / len(abs_errors)
    max_rel = max(e["rel_error"] for e in errors)
    dp = pressure_drop(p)
    re = reynolds_number(p)

    return {
        "re": re,
        "delta_p_analytical_pa": dp,
        "u_centerline_analytical": u_max_an,
        "u_bulk": p.bulk_velocity,
        "max_abs_error": max_abs,
        "mean_abs_error": mean_abs,
        "max_rel_error": max_rel,
        "rel_error_normalization": "centerline_velocity",
        "points": errors,
        "laminar_ok": re < 2300,
    }


def compare_pressure_drop(p: PipeParams, delta_p_kinematic: float) -> dict:
    """Compare a sampled kinematic pressure drop with the analytical Δp.

    Incompressible OpenFOAM stores ``p/ρ`` (m²/s²). Multiply by density to get
    pascals, then compare with :func:`pressure_drop`
    (``32 μ L U_bulk / D²``, equal to ``8 μ L Q / (π R⁴)``).

    ``delta_p_rel_error`` is ``|sampled - analytical| / |analytical|``.
    """
    if p.density <= 0:
        raise ValueError("Density must be positive to convert kinematic pressure to pascals.")
    analytical = pressure_drop(p)
    sampled_pa = p.density * float(delta_p_kinematic)
    abs_err = abs(sampled_pa - analytical)
    rel = abs_err / max(abs(analytical), 1e-12)
    return {
        "delta_p_kinematic": float(delta_p_kinematic),
        "delta_p_sampled_pa": sampled_pa,
        "delta_p_analytical_pa": analytical,
        "delta_p_abs_error_pa": abs_err,
        "delta_p_rel_error": rel,
    }


def validation_gate_failures(
    *,
    u_max_rel_error: float,
    delta_p_rel_error: float,
    tolerances: Mapping[str, float],
    validating: bool,
) -> list[str]:
    """Reasons the coarse-mesh gates reject a comparison.

    An empty list means the centerline velocity and pressure-drop errors are
    under the recorded limits and the comparison is from a real OpenFOAM mode.
    """
    failures: list[str] = []
    if not validating:
        failures.append("comparison is non-validating (mock OpenFOAM)")
    u_limit = float(tolerances["centerline_velocity_rel_error_max"])
    dp_limit = float(tolerances["pressure_drop_rel_error_max"])
    if float(u_max_rel_error) >= u_limit:
        failures.append(
            f"centerline velocity relative error {float(u_max_rel_error):.4g} "
            f"is not under {u_limit:.4g}"
        )
    if float(delta_p_rel_error) >= dp_limit:
        failures.append(
            f"pressure-drop relative error {float(delta_p_rel_error):.4g} "
            f"is not under {dp_limit:.4g}"
        )
    return failures


@dataclass(frozen=True)
class PlanarChannelParams:
    """2D planar channel, SI units. Pressure in OpenFOAM is kinematic."""

    height: float  # H, m, full wall-to-wall height
    length: float  # m
    kinematic_viscosity: float  # nu, m²/s
    density: float  # kg/m³, used to report pascals
    mean_velocity: float  # m/s, bulk speed through the channel
    pressure_driven: bool = False
    imposed_delta_p_kinematic: float | None = None


def half_height(p: PlanarChannelParams) -> float:
    """h = H/2."""
    return 0.5 * p.height


def planar_centerline_velocity(p: PlanarChannelParams) -> float:
    """u_max = 1.5 * U_mean for laminar planar Poiseuille flow."""
    return 1.5 * p.mean_velocity


def planar_axial_velocity(p: PlanarChannelParams, y: float) -> float:
    """u(y) = 1.5 U_mean (1 - (y/h)²), with y measured from the centerline."""
    h = half_height(p)
    if h <= 0:
        raise ValueError("Channel height must be positive.")
    if abs(y) > h + 1e-9:
        raise ValueError(f"y={y} is outside the channel half-height {h}.")
    return planar_centerline_velocity(p) * (1.0 - (y / h) ** 2)


def mean_velocity_from_kinematic_drop(
    *,
    height: float,
    length: float,
    nu: float,
    delta_p_kinematic: float,
) -> float:
    """U_mean from an imposed kinematic drop: H² (p_in - p_out) / (12 nu L)."""
    if height <= 0 or length <= 0 or nu <= 0:
        raise ValueError("Height, length, and nu must be positive.")
    return (height**2) * float(delta_p_kinematic) / (12.0 * nu * length)


def dynamic_viscosity(p: PlanarChannelParams) -> float:
    """μ = ρ nu."""
    return p.density * p.kinematic_viscosity


def pressure_gradient(p: PlanarChannelParams) -> float:
    """dp/dx in Pa/m. Negative when the mean velocity is positive.

    dp/dx = -12 μ U_mean / H².
    """
    if p.height <= 0:
        raise ValueError("Channel height must be positive.")
    return -12.0 * dynamic_viscosity(p) * p.mean_velocity / (p.height**2)


def planar_pressure_drop(p: PlanarChannelParams) -> float:
    """Inlet-to-outlet drop in pascals over the full length.

    A pressure-driven case uses ρ times the imposed kinematic drop. A
    velocity-driven case uses -dp/dx * L from the mean velocity.
    """
    if p.density <= 0:
        raise ValueError("Density must be positive to report pascals.")
    if p.pressure_driven:
        if p.imposed_delta_p_kinematic is None:
            raise ValueError("Pressure-driven channel is missing the imposed drop.")
        return p.density * float(p.imposed_delta_p_kinematic)
    return -pressure_gradient(p) * p.length


def planar_reynolds_number(p: PlanarChannelParams) -> float:
    """Re_H = U_mean H / nu."""
    if p.kinematic_viscosity <= 0:
        raise ValueError("nu must be positive.")
    return p.mean_velocity * p.height / p.kinematic_viscosity


def compare_planar_velocity_profile(
    p: PlanarChannelParams,
    y_positions: list[float],
    numerical_u: list[float],
) -> dict:
    """Compare axial speed with u(y). Error is normalized by the centerline.

    The local analytical speed is zero at the wall, so the denominator is
    u_centerline = 1.5 U_mean.
    """
    if len(y_positions) != len(numerical_u):
        raise ValueError("y positions and numerical_u must have the same length.")
    if not y_positions:
        raise ValueError("Need at least one sample point.")

    u_center = planar_centerline_velocity(p)
    u_scale = max(abs(u_center), 1e-12)
    errors: list[dict] = []
    abs_errors: list[float] = []
    for y, u_num in zip(y_positions, numerical_u, strict=True):
        u_an = planar_axial_velocity(p, y)
        err = abs(u_num - u_an)
        abs_errors.append(err)
        errors.append(
            {
                "y": y,
                "u_numerical": u_num,
                "u_analytical": u_an,
                "abs_error": err,
                "rel_error": err / u_scale,
            }
        )
    return {
        "re": planar_reynolds_number(p),
        "u_centerline_analytical": u_center,
        "u_mean": p.mean_velocity,
        "max_abs_error": max(abs_errors),
        "mean_abs_error": sum(abs_errors) / len(abs_errors),
        "max_rel_error": max(point["rel_error"] for point in errors),
        "rel_error_normalization": "centerline_velocity",
        "points": errors,
        "laminar_ok": planar_reynolds_number(p) < 2300,
    }


def compare_planar_pressure_drop(
    p: PlanarChannelParams,
    delta_p_window_kinematic: float,
    window_dx: float,
) -> dict:
    """Scale a cell-centered window drop to length L and compare in pascals."""
    if window_dx <= 0:
        raise ValueError("Pressure window must span a positive distance.")
    if p.length <= 0:
        raise ValueError("Channel length must be positive.")
    kinematic_full = float(delta_p_window_kinematic) * (p.length / window_dx)
    analytical = planar_pressure_drop(p)
    sampled_pa = p.density * kinematic_full
    abs_err = abs(sampled_pa - analytical)
    rel = abs_err / max(abs(analytical), 1e-12)
    return {
        "delta_p_window_kinematic": float(delta_p_window_kinematic),
        "window_dx": window_dx,
        "delta_p_kinematic": kinematic_full,
        "delta_p_sampled_pa": sampled_pa,
        "delta_p_analytical_pa": analytical,
        "delta_p_abs_error_pa": abs_err,
        "delta_p_rel_error": rel,
        "dp_dx_analytical_pa_per_m": pressure_gradient(p),
    }
