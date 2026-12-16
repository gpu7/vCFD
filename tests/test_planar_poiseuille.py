"""Planar Poiseuille formulas for the Wolf Dynamics channel."""

import math

from vcfd.analytics.poiseuille import (
    PlanarChannelParams,
    compare_planar_pressure_drop,
    mean_velocity_from_kinematic_drop,
    planar_axial_velocity,
    planar_centerline_velocity,
    planar_pressure_drop,
    pressure_gradient,
)


def _velocity_driven() -> PlanarChannelParams:
    return PlanarChannelParams(
        height=1.0,
        length=10.0,
        kinematic_viscosity=0.01,
        density=1.0,
        mean_velocity=1.0,
    )


def test_planar_profile_and_pressure_drop():
    params = _velocity_driven()
    assert planar_centerline_velocity(params) == 1.5
    assert planar_axial_velocity(params, 0.0) == 1.5
    assert planar_axial_velocity(params, 0.5) == 0.0
    assert planar_axial_velocity(params, -0.5) == 0.0
    assert math.isclose(planar_axial_velocity(params, 0.25), 1.125)
    assert math.isclose(pressure_gradient(params), -0.12)
    assert math.isclose(planar_pressure_drop(params), 1.2)


def test_case1_mean_velocity_from_imposed_drop():
    mean = mean_velocity_from_kinematic_drop(
        height=1.0,
        length=10.0,
        nu=0.01,
        delta_p_kinematic=1.53103,
    )
    assert math.isclose(mean, 1.2758583333333333)
    params = PlanarChannelParams(
        height=1.0,
        length=10.0,
        kinematic_viscosity=0.01,
        density=1.0,
        mean_velocity=mean,
        pressure_driven=True,
        imposed_delta_p_kinematic=1.53103,
    )
    assert math.isclose(planar_centerline_velocity(params), 1.9137875)
    assert math.isclose(planar_pressure_drop(params), 1.53103)
    window_dx = 0.5
    window_drop = 1.53103 * (window_dx / params.length)
    drop = compare_planar_pressure_drop(params, window_drop, window_dx)
    assert math.isclose(drop["delta_p_sampled_pa"], 1.53103)
    assert math.isclose(drop["delta_p_rel_error"], 0.0, abs_tol=1e-9)


def test_density_scales_pascals():
    params = PlanarChannelParams(
        height=1.0,
        length=10.0,
        kinematic_viscosity=0.01,
        density=1000.0,
        mean_velocity=1.0,
    )
    assert math.isclose(planar_pressure_drop(params), 1200.0)
    assert math.isclose(pressure_gradient(params), -120.0)
