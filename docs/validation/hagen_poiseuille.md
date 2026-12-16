# Hagen–Poiseuille validation baseline

Official record from the voice-driven case `full_test`. The solve is OpenFOAM 2506 `simpleFoam` on a CPU Docker run. The latest written time is 2000. Mock OpenFOAM writes a placeholder field and is not this baseline.

Machine-readable copy: [`tests/validation_data.json`](../../tests/validation_data.json).

## Case

| Quantity | Value |
| --- | --- |
| Case | `full_test` |
| Solver | `simpleFoam`, OpenFOAM 2506 |
| Time | 2000 |
| Geometry | radius 0.05 m, length 1.0 m, 5° wedge |
| Flow | bulk 0.1 m/s, viscosity 0.1 Pa·s, density 1000 kg/m³ |
| Reynolds number | 100 |
| Mesh | 50 axial × 20 radial cells |

## Comparison

Velocity error is `|u_numerical − u_analytical| / u_centerline`, with `u_centerline = 2 U_bulk`. The sampled inlet-to-outlet drop is kinematic pressure times density, compared in pascals with `Δp = 32 μ L U_bulk / D²`.

| Quantity | Analytical | Numerical | Relative error |
| --- | --- | --- | --- |
| Centerline velocity | 0.2 m/s | 0.199218 m/s | 0.391% |
| Pressure drop | 32 Pa | 38.255 Pa | 19.5% |
| Max profile error | — | — | 7.12% of centerline speed |

The profile error uses the same centerline scale. Axial averages on this pipe include the entrance (`L/D = 10`), so the profile error is larger than the centerline error.

## Pass gates

On this coarse mesh a run passes when both of these hold:

- Centerline velocity relative error is under 1%.
- Pressure-drop relative error is under 25%.

The recorded profile error is evidence, not a gate. This baseline passes both gates.

`./scripts/regression_pipe.sh` runs this geometry with Docker OpenFOAM and exits non-zero when either gate fails. Workflow `Pipe regression` runs that script on demand and nightly. Mock pytest does not.
