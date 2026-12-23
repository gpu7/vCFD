# inhaler-passage-3d — GPU campaign 2026-12-23

Case Study #3 of the guarded CPU vs CPU+GPU campaign. **Idealized and illustrative geometry — not a specific commercial device.**

Two tangential inlets feed a swirl chamber. The flow leaves through a central nozzle. The CAD was built in-house with CadQuery. This record is the 100k serial CPU campaign run on EC2 `openfoam-gpu` (`g4dn.xlarge`, Tesla T4) in `vcfd-openfoam-cuda:v2506`. Hourly list price $0.526/hr, us-east-1, recorded 2026-12-23.

The steady laminar `simpleFoam` solve did not converge. Parallel CPU, GPU, 300k, and 1M solves were not started.

## Headline

- CAD export about 0.05 s (in-house CadQuery, as recorded on the project README).
- `snappyHexMesh` + `checkMesh` passed: **117,756 cells**, Mesh OK. Harness mesh time **35.1 s**. `snappyHexMesh` reported 32.46 s. `checkMesh`: max non-orthogonality 33.9, max skewness 2.28, max aspect ratio 4.38.
- Steady laminar `simpleFoam` reached the 2,000-iteration cap and did not converge. Residuals flattened and oscillated: p about 0.22–0.30 and U about 0.02–0.06, against the 1e-4 target.
- Pressure drop oscillated. Iterations 1500–2000: mean **7.75 Pa**, range **7.29–8.26 Pa**. Value at iteration 2000: **7.90 Pa**.
- Chamber vorticity at iteration 2000: median **649 s⁻¹**, 95th percentile **4,520 s⁻¹**.
- `run.json` records `stop_reason` `wall_clock`, 1314 iterations, solve 1164 s, wall 1209 s, return code 124. The solver had already completed iteration 2000 in about 695 s. The harness `_solve_monitored` O(N²) log-parsing lag caused that mismatch. Details below.

## Mesh

| Item | Value |
| --- | --- |
| CAD export | about 0.05 s |
| Background + surface | 100k campaign level, 117,756 cells |
| `snappyHexMesh` | 32.46 s |
| Harness mesh time | 35.1087 s |
| `checkMesh` | passed, Mesh OK, 0 failed checks |

## Unconverged 2,000-iteration solve

The solver wrote time directory 2000 and `postProcessing` through iteration 2000 at 19:52:29 UTC (12:52 PM MT). Mesh finished at 19:40:53 UTC, so solver execution was about 695 s. `residualControl` is 1e-4. The solve hit `endTime` 2000 with residuals still two to three orders of magnitude above that target.

`c3_residuals_to_iter1314.csv` is the residual history the harness saved. From about iteration 30 the residuals plateau and oscillate. Last 50 saved iterations (1265–1314): p 0.221–0.300, Ux 0.029–0.036, Uy 0.038–0.055, Uz 0.025–0.035.

`c3_pressure_history_to_iter2000.csv` is the full `postProcessing` pressure-drop history at density 1.2 kg/m³:

| Window | Δp |
| --- | --- |
| Iteration 2000 | 7.899 Pa (7.90 Pa) |
| Iterations 1500–2000 mean | 7.755 Pa (7.75 Pa) |
| Iterations 1500–2000 min / max | 7.295 / 8.264 Pa (7.29–8.26 Pa) |
| Iterations 1500–2000 std | 0.246 Pa |

`run.json` `delta_p_pa` is 7.553 Pa, sampled from the truncated harness view. The `postProcessing` series through iteration 2000 is the pressure-drop record.

`u_max` in `run.json` is 3.17 m/s, taken at metrics time 2000.

Chamber vorticity at iteration 2000, ParaView point values: median 649.3 s⁻¹, 95th percentile 4520.3 s⁻¹, 99th percentile 25548.8 s⁻¹. Maxima are dominated by degenerate cells; use the percentiles.

No retry and no geometry change were made.

## Harness `_solve_monitored` O(N²) log-parsing lag

The solver finished 2000 iterations and wrote fields at 19:52:29 UTC. The harness stdout reader calls `early_stop_reason` per line and is O(N²) in the growing log. It lagged behind the solver. The 1200 s per-run wall clock expired at about 20:00:17 UTC while the reader was still draining output. The harness then stopped the already-finished container and saved only the log up to iteration 1314.

That is why `run.json` records:

| Field | Recorded value |
| --- | --- |
| `converged` | false |
| `stop_reason` | `wall_clock` |
| `iterations` | 1314 |
| `solve_time_sec` | 1164.45 |
| `wall_time_sec` | 1208.78 |
| `solve_returncode` | 124 |
| `metrics_time` | 2000 |

The residual CSV ends at 1314 because that is the log the harness saved. The pressure-drop CSV and the ParaView figures use the fields written at iteration 2000. This results record does not change the harness.

## Figures

Geometry is idealized and illustrative. The solve is unconverged at the 2000-iteration cap.

![Idealized inhaler geometry, 100k mesh](inhaler_geometry.png)

![Velocity magnitude on the chamber mid-plane, iteration 2000](inhaler_velocity_slice.png)

![Chamber vorticity, iteration 2000](inhaler_swirl.png)

![Residuals to iteration 1314 and pressure drop to iteration 2000](c3_residual_and_pressure_history.png)

## What this folder holds

| File | Role |
| --- | --- |
| `RESULTS.md` | This write-up |
| `run.json` | Harness run record (`wall_clock`, 1314 iterations) |
| `c3_residuals_to_iter1314.csv` | Initial residuals saved by the harness |
| `c3_pressure_history_to_iter2000.csv` | `postProcessing` pressure drop through iteration 2000 |
| `inhaler_geometry.png`, `inhaler_velocity_slice.png`, `inhaler_swirl.png` | ParaView figures at iteration 2000 |
| `c3_residual_and_pressure_history.png` | Residual and pressure-drop history |

Root `.gitignore` ignores every `results/` directory. `cases/projects/.gitignore` treats a path segment that starts with a digit as a solved time directory, which also matches `2026-12-23_gpu_campaign`. Both files have a negation for this folder. Solved time directories, VTK, `postProcessing/`, and solver logs stay out of Git.

## Missing from this record

- Solved time directories and `constant/polyMesh` are not committed.
- The full solver log through iteration 2000 is not committed. The harness saved residuals only through iteration 1314.
- Parallel CPU, GPU, 300k, and 1M solves were not run.
