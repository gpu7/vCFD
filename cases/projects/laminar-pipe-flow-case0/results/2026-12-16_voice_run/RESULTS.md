# laminar-pipe-flow-case0 — voice run 2026-12-16

Validation evidence for the T2 planar laminar channel (`icoFoam`, transient, Re = 100). Collected read-only from the owner's MacBook Pro on Dec 16, 2026. The live case was not modified for this collection.

The voice run's own `compare_to_analytical` result was not written to disk. The comparison figures below are a re-run of the repository `compare_to_analytical` (`planar_compare`) on the box against the copied t = 20 fields. The outlet profile and the raw pressure drop were computed on the box from those same fields by `analysis/validate_channel.py`. Every number below is taken from that re-run, from the solver log, or from that field comparison.

The committed project was not run in place. The live run is `cases/workspace/channel0/` (`vcfd.json`: `"project": "laminar-pipe-flow-case0"`, solver `icoFoam`, geometry `planar_channel`).

## Headline

- Reached `endTime` 20: 400 steps, `deltaT` 0.05. Max Courant number over the run 0.735. Final residuals Ux 1.31e-08, Uy 7.84e-09, p 8.80e-07. Steady: max |U(15) − U(20)| = 4.0e-07.
- `compare_to_analytical` re-run, default window x 8–9 m: numerical max velocity **1.4697 m/s** vs centerline 1.5 (2.02%); pressure drop **1.181 vs 1.2 Pa** (1.56%). Density 1 kg/m³ assumed (kinematic pressure).
- Outlet max Ux **1.4701556 m/s** (−1.99% vs 1.5, −1.00% vs the parabola at the cell centres y = ±0.05). Profile max absolute error 0.99% of u_max, L2 0.92%.
- Raw inlet-to-outlet pressure drop **1.5310 vs 1.2** (+27.6%, entry-region losses). Developed gradient (x ≥ 5) **−0.11889 vs −0.12** (−0.92%).

## Run

| Item | Value |
| --- | --- |
| Case created (`vcfd.json` mtime) | Dec 16, 2026 14:44:01 MST |
| Mesh written (`polyMesh` mtime) | Dec 16, 2026 14:44:39 MST |
| Solver job | `5087952ba93e` |
| Job state | finished, returncode 0 |
| Started | 14:45:23 MST |
| Finished | 14:45:25 MST |
| ParaView export | 14:47:12–14:47:13 MST |
| OpenFOAM | 2506 (Build `_615aae61-20250627`) |
| Exec | `icoFoam` |
| Case path in the container | `/work/channel0` |
| Log clock | 21:45:24 UTC = 14:45:24 MST |
| Image | `opencfd/openfoam-default:2506` |

Job command:

```text
docker run --rm -v /Users/richardcasey/vcfd/cases/workspace:/work opencfd/openfoam-default:2506 ... cd '/work/channel0'; 'icoFoam'
```

`log.icoFoam` in this folder is the job stdout. There was no separate `log.icoFoam` in the case directory. `ExecutionTime` 0.6 s. The log ends with `End`.

## compare_to_analytical

This section is a re-run of the repository tool, not the voice agent's original return value. No saved output of the MCP `compare_to_analytical` call for this run exists on the Mac. The MCP server writes its result to the voice session and does not write a file.

The re-run used `compare_to_analytical` from gpu7/vCFD master `6091b54` (PR #47). The Mac checkout was at `efacabd`. `server.py`, `planar_compare.py`, and `case_spec.py` are byte-identical between those two commits. It ran read-only on the copied `channel0` case with `VCFD_OPENFOAM_MODE=docker`, so `validating` is true. The tool selects the planar model from `case.yaml` `geometry: planar_channel` (`planar_compare`). Script: `analysis/run_compare_to_analytical.py`. Full output: `analysis/compare_to_analytical_rerun.json`. Fields are the run's time `20`.

Default sample window (80–90% of L, x from 8 to 9 m). Verbatim summary:

> Planar Poiseuille comparison for 'channel0' at time 20: mean velocity 1 m/s, centerline 1.5 m/s. Numerical max velocity 1.4697 m/s (2.02% from centerline). Pressure drop 1.181 Pa sampled, 1.2 Pa analytical (1.56% relative). Sampled x from 8 to 9 m. Density 1 kg/m³.

Warning: "No density in case.yaml. Kinematic pressure is reported in pascals at density 1 kg/m³." `validating` true, Re 100, `laminar_ok` true, `openfoam_mode` docker.

| Window | u_max numerical | from centerline 1.5 | profile max abs error (rel. to centerline) | mean abs error | dp sampled (Pa, over L = 10) | dp analytical | dp rel. error |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 8–9 m (default) | 1.4697037 | 2.02% | 0.015638 (1.04%) | 0.009013 | 1.1813 | 1.2 | 1.556% |
| 8–9.5 m | 1.4699559 | 2.00% | 0.015471 (1.03%) | 0.008947 | 1.1807 | 1.2 | 1.612% |
| 5–10 m | 1.4701556 | 1.99% | 0.018130 (1.21%) | 0.009994 | 1.1909 | 1.2 | 0.758% |
| 0–10 m (whole length) | 1.4701556 | 1.99% | 0.080749 (5.38%) | 0.046154 | 1.5405 | 1.2 | 28.4% |

The tool's pressure drop is the window gradient scaled to the full length L. The 0–10 m window includes the developing entry region, which is why that pressure error is 28.4%. Profile errors are relative to the 1.5 m/s centerline (`rel_error_normalization: centerline_velocity`).

## Settings as run

- Domain x [0, 10], y [−0.5, 0.5] (H = 1 m), z [0, 0.1]
- `blockMesh` 100 × 10 × 1, uniform grading; 1000 cells, 2222 points (owner header)
- Patches: top/bottom wall, inlet/outlet patch, front/back empty
- nu = 0.01; inlet U = (1 0 0) `fixedValue`; outlet U `zeroGradient`; walls no-slip; inlet p `zeroGradient`; outlet p `fixedValue` 0 (kinematic p)
- Re = U·H/nu = 100
- `icoFoam` transient, PISO, `nCorrectors` 1, `nNonOrthogonalCorrectors` 0
- `startTime` 0, `endTime` 20, `deltaT` 0.05 (400 time steps); `writeControl` runTime, `writeInterval` 1, `purgeWrite` 0
- Schemes: `ddt` Euler; `grad` Gauss linear; `div(phi,U)` Gauss linear; `laplacian` Gauss linear orthogonal
- Solvers: p GAMG tol 1e-6 relTol 0.01 (`pFinal` relTol 0); U PBiCG/DILU tol 1e-8
- `controlDict` functions: `minmaxdomain` (`fieldMinMax`, ran) and `inMassFlow`, `outMassFlow`, `inPre`, `outMax` (type `surfaceRegion`)

OpenFOAM 2506 does not know function type `surfaceRegion`. The log contains 4 `Unknown function type surfaceRegion` warnings. Those four objects produced no output. The log also contains 5 `functionObjectLibs` instead of `libs` IOWarnings (deprecated keyword), one for each function object including `minmaxdomain`. They are unchanged in this record. See Follow-up.

## Dictionaries

No deviations. The SHA-256 of every committed file (`system/*`, `constant/transportProperties`, `0/U`, `0/p`, `README.FIRST`, `README.md`, `case.yaml`, `gnuplot/*`, `python/*`) matched between `cases/projects/laminar-pipe-flow-case0` and `cases/workspace/channel0`. See `analysis/sha256_settings_compare.csv`.

The only difference is the committed placeholder `constant/polyMesh/.gitkeep`, which is absent in the run because `blockMesh` wrote the mesh there.

The run added time directories 1..20, `constant/polyMesh/*`, `postProcessing/`, `VTK/`, `channel0.foam`, and `vcfd.json`. Those field, mesh, and VTK files are not in this folder.

At collection, `case.yaml` in both the project and the workspace still said `status: inputs imported, not yet run`.

## Time stepping

Ran from t = 0 to t = 20 (`endTime` reached). 400 time steps. Final time directory 20 (`20/uniform/time`: index 400, `deltaT` 0.05).

Written time directories: 0, 1, 2, …, 20.

Courant number: max over the run 0.735 (t ≈ 14.8). At t = 20, mean 0.5029, max 0.7351.

Final (t = 20) initial residuals:

| Field | Initial residual |
| --- | --- |
| Ux | 1.3108025e-08 |
| Uy | 7.8441061e-09 |
| p | 8.8005151e-07 |

Cumulative continuity error at t = 20: 4.4377733e-08.

Steady state was reached well before `endTime`:

| Comparison | Max absolute difference |
| --- | --- |
| \|U(15) − U(20)\| | 4.0e-07 |
| \|U(19) − U(20)\| | 3.0e-07 |
| \|p(15) − p(20)\| | 0 (written precision) |
| \|U(10) − U(20)\| | 8.1e-05 |

Per-time-step Courant numbers, residuals, and continuity: `analysis/timesteps.csv`.

Field ranges at t = 20: p in [0.0058897212, 1.6755988] (cell values), Ux max 1.4701556, max |Uy| 0.11073663.

## Outlet profile

Outlet patch, `zeroGradient`, so the values are the adjacent cell values (x = 9.95 cell column). Computed from `20/U` and the mesh.

| y (m) | Ux computed | Ux analytical | rel. diff |
| --- | --- | --- | --- |
| −0.45 | 0.29426874 | 0.285 | +3.252% |
| −0.35 | 0.76498346 | 0.765 | −0.002% |
| −0.25 | 1.1178083 | 1.125 | −0.639% |
| −0.15 | 1.3527888 | 1.365 | −0.895% |
| −0.05 | 1.4701556 | 1.485 | −0.998% |
| 0.05 | 1.4701556 | 1.485 | −0.998% |
| 0.15 | 1.3527888 | 1.365 | −0.895% |
| 0.25 | 1.1178083 | 1.125 | −0.639% |
| 0.35 | 0.76498346 | 0.765 | −0.002% |
| 0.45 | 0.29426875 | 0.285 | +3.252% |

Analytical reference (planar Poiseuille, U_mean = 1, H = 1, nu = 0.01): u_max = 1.5 m/s, u(y) = 1.5·(1 − (y/0.5)²), dp = 12·nu·L·U/H² = 1.2 (kinematic), dp/dx = −0.12.

- Max Ux (near centreline, cells at y = ±0.05): **1.4701556 m/s**
  - vs analytical centreline 1.5: **−1.99%**
  - vs analytical at the cell centres y = ±0.05 (1.485): −1.00%
- Outlet mean Ux: 1.000000981 m/s (mass conserved)
- Profile max absolute error vs the parabola: 0.014844 m/s = **0.99% of u_max** (at y = ±0.05); L2 relative error 0.92%
- The profile is still developing from the uniform inlet. Max profile error falls from 42.3% at x = 0.05 to 1.87% at x = 4.95, 1.19% at x = 6.95, and 0.99% at x = 9.95 (`analysis/validation.json` stations).

The exact solution of the 2nd-order finite-volume scheme on this 10-cell uniform mesh is u = [50, 130, 190, 230, 250, 250, 230, 190, 130, 50]/170, peak 1.470588. The computed outlet profile is within 0.00043 m/s (0.029% of 1.5) of that discrete solution, so the ~1–2% deficit vs the continuum parabola is consistent with the coarse 10-cell cross-stream mesh.

## Pressure

- Inlet patch mean p (`zeroGradient`, first cell column x = 0.05): 1.5310206
- Outlet patch p (`fixedValue`): 0
- **Inlet-to-outlet pressure drop: 1.5310 vs analytical 1.2, +27.6%.** The inlet is uniform U = 1, and the developing entry region adds extra pressure loss, so this drop is larger than the fully developed analytical drop.
- Cell-column means: x = 0.05 → 1.53102, x = 9.95 → 0.00589; drop 1.52513 vs 1.188 analytic over 9.9 m (+28.4%, matches the tool's 0–10 m window)
- Developed-region gradient (linear fit of column-mean p, x ≥ 5): **−0.11889 vs −0.12, −0.92%**; x ≥ 7: −0.11818 (−1.52%); x ≥ 8: −0.11800 (−1.66%)
- Developed gradient extrapolated over L = 10 m: 1.1889 vs 1.2 (−0.92%)

## ParaView export

On the Mac: `/Users/richardcasey/vCFD/cases/workspace/channel0/channel0.foam` (empty marker, 14:47:13 MST), `VTK/` (`channel0.vtm.series` mapping `channel0_0` … `channel0_400` `.vtm` to times 0 … 20; the suffix is the time-step index; each has `internal.vtu` and `boundary/{top,bottom,inlet,outlet}.vtp`), and `/Users/richardcasey/vCFD/cases/workspace/channel0_paraview.zip` (1,671,558 bytes, 284 entries, sha256 `444acccc5b542195237ba606c71961ba09813cb7d610895286ca28fe57630089`, zip test OK). The zip holds the case dictionaries, `polyMesh`, time dirs 0–20, `postProcessing`, and `VTK/`. It does not hold `channel0.foam` or `vcfd.json`. The zip and VTK trees are not in Git.

## What this folder holds

| File | Role |
| --- | --- |
| `RESULTS.md` | This write-up |
| `log.icoFoam` | Solver stdout for job `5087952ba93e` |
| `job.json` | Job record |
| `vcfd.json` | Workspace case metadata |
| `fieldMinMax.dat` | `minmaxdomain` output |
| `analysis/run_compare_to_analytical.py` | Re-run of the repository `compare_to_analytical` |
| `analysis/compare_to_analytical_rerun.json` | That re-run, default window and three extra windows |
| `analysis/validate_channel.py` | Script that wrote the field comparison |
| `analysis/validate_channel.stdout.txt` | Stdout of that script |
| `analysis/validation.json` | Structured field comparison |
| `analysis/outlet_profile.csv` | Outlet Ux samples |
| `analysis/profile_x9.95_cells.csv` | x = 9.95 cell-column profile |
| `analysis/timesteps.csv` | Per-step Courant number, residuals, continuity |
| `analysis/sha256_settings_compare.csv` | Project vs workspace dictionary hashes |

`analysis/validate_channel.py` reads the mesh from a sibling `cases/workspace/channel0` layout used during collection. The mesh is not committed, so the script is the record of the calculation.

Root `.gitignore` ignores every `results/` directory. `cases/projects/.gitignore` treats a path segment that starts with a digit as a solved time directory, which also matches `2026-12-16_voice_run`. Both files have a negation for this folder only. `VTK/`, `postProcessing/`, `*.log`, `*.zip`, and solved time directories stay ignored. The solver log is committed as `log.icoFoam` so `*.log` does not exclude it.

## Missing from the run directory

- No saved `compare_to_analytical` output from the voice run. The tool numbers here are a box re-run of the repository function.
- No `blockMesh` or `checkMesh` logs were found (no `log.*` files in the case; `.vcfd/jobs` holds only the `icoFoam` job for `channel0`). Mesh quality metrics are therefore not available. The mesh is evidenced by `polyMesh` (1000 cells) only.
- The tutorial `surfaceRegion` monitors did not run, so their mass-flow and pressure output is absent.

## Follow-up

These items are recorded here and are not changed in this project.

- The four tutorial `surfaceRegion` function objects (`inMassFlow`, `outMassFlow`, `inPre`, `outMax`) are unknown in OpenFOAM v2506. The solver logged warnings and wrote no output from them. This record does not change `system/controlDict`.
- `controlDict` still uses the deprecated `functionObjectLibs` keyword. OpenFOAM 2506 logged five IOWarnings asking for `libs` instead. This record does not change `system/controlDict`.
- `compare_to_analytical` returns its result to the voice agent and does not write it next to the case. A later change could save that JSON beside the case so the voice-run numbers do not have to be re-run.
- No mesh logs were kept for this run.
