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
