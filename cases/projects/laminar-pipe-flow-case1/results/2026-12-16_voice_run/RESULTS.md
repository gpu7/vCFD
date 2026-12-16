# laminar-pipe-flow-case1 — voice run 2026-12-16

Validation evidence for the T2 planar laminar channel (`icoFoam`, transient, pressure-driven). Collected read-only from the owner's Mac on Dec 16, 2026. The live case was not modified for this collection.

The committed project was not run in place. The live run is `cases/workspace/channel1/` (`vcfd.json`: `"project": "laminar-pipe-flow-case1"`, solver `icoFoam`, geometry `planar_channel`).

`validation.json` in this folder is the file `compare_to_analytical` wrote during the voice run (PR #49). It is byte-identical to `cases/workspace/channel1/validation.json` (4481 bytes, sha256 `555c83b7025da203d0cd933ee0ad57925b45bd7e3176517d144800b16b5c0c34`). Outlet profiles, steadiness, and the developed pressure gradient were computed on the box from the copied fields. Every number below is taken from that voice-run JSON, from the solver log, or from those field files.

## Key finding

The run completed and had not reached steady state at `endTime` 20. `icoFoam` returned 0 and the log ends with `End`, but the flow starts from rest and is still accelerating. This record is not a validation.

- Outlet-column mean Ux: 0.9995 at t = 15, 1.0739 at t = 18, 1.0943 at t = 19, **1.1128 at t = 20**. It is still rising by about 0.0185 m/s per second.
- Final initial residuals are about 1e-3 (Ux 1.0278446e-03, Uy 1.8290429e-03), not the ~1e-8 seen on the steady case0 run. Max |U(19) − U(20)| = 0.0293.
- The mean velocity at t = 20 is **1.1128 m/s (Re_H 111.3)**. That is neither the design point of 1 m/s (Re_H 100) nor the steady mean implied by the imposed pressure drop, 1.275858 m/s (Re 127.6).
- A rough extrapolation of the slowing increments gives a steady mean of about 1.30 m/s (the fit below is about 1.298 m/s). That is an estimate, not a measurement. It sits near the fully developed value 1.2759 m/s. A longer `endTime` is required before this case can be called validated.

## Run

| Item | Value |
| --- | --- |
| Case created (`vcfd.json` mtime) | Dec 16, 2026 15:11:04 MST |
| Mesh written (`polyMesh` mtime) | Dec 16, 2026 15:12:13 MST |
| Solver job | `369f674a0706` |
| Job state | finished, returncode 0 |
| Started | 15:13:03 MST |
| Finished | 15:13:04 MST |
| `compare_to_analytical` wrote `validation.json` | 15:14:12 MST |
| ParaView export | 15:15:12 MST |
| OpenFOAM | 2506 (Build `_615aae61-20250627`) |
| Exec | `icoFoam` |
| Case path in the container | `/work/channel1` |
| Log clock | 22:13:03 UTC = 15:13:03 MST |
| Image | `opencfd/openfoam-default:2506` |
| Mac repo | master `de5b189` (PR #49) |

Job command:

```text
docker run --rm -v /Users/richardcasey/vcfd/cases/workspace:/work opencfd/openfoam-default:2506 ... cd '/work/channel1'; 'icoFoam'
```

`log.icoFoam` in this folder is the job stdout. There was no separate `log.icoFoam` in the case directory. `ExecutionTime` 0.64 s. The log ends with `End`.

## compare_to_analytical

The voice run wrote this result. PR #49 (`de5b189`, merged 15:07:20 MST) makes `compare_to_analytical` write its full result to `<case>/validation.json` and replace it on the next call. On the Mac the file is `/Users/richardcasey/vCFD/cases/workspace/channel1/validation.json`. It was written about 68 s after the solver finished and about 60 s before the ParaView export. `data.validation_path` is that Mac path and `data.openfoam_mode` is `docker`. `success` is true.

Verbatim summary:

> Planar Poiseuille comparison for 'channel1' at time 20: mean velocity 1.27586 m/s, centerline 1.91379 m/s. Numerical max velocity 1.62305 m/s (15.19% from centerline). Pressure drop 1.522 Pa sampled, 1.531 Pa analytical (0.572% relative). Sampled x from 8 to 9 m. Density 1 kg/m³. Mean velocity comes from the imposed pressure drop.

Warning: "No density in case.yaml. Kinematic pressure is reported in pascals at density 1 kg/m³."

| Item | Value |
| --- | --- |
| `validating` | true |
| `pressure_driven` | true |
| `laminar_ok` | true |
| Re | 127.58583333333333 (summary rounds this to 127.5858) |
| `u_mean` | 1.2758583333333333 m/s, from the imposed drop |
| `u_centerline_analytical` | 1.9137875 m/s |
| `u_max_numerical` | 1.6230522 m/s |
| `u_max_rel_error` | 0.151916 (15.19% from centerline) |
| `max_abs_error` | 0.271612 |
| `mean_abs_error` | 0.169399 |
| `max_rel_error` | 0.141924, normalized by centerline velocity |
| Window | x 8–9 m (`window_dx` 0.9, window drop 0.137004) |
| `delta_p_sampled_pa` | 1.5222664888888908 |
| `delta_p_analytical_pa` | 1.53103 |
| `delta_p_rel_error` | 0.005724 (0.572%) |
| `dp_dx_analytical_pa_per_m` | −0.153103 |

Case 1 has no inlet velocity, so the tool takes U_mean from the imposed drop, H²·Δp/(12·ν·L) = 1.27586 m/s. That reference is the steady fully developed mean. The tool does not use the computed mean velocity, and it does not check whether the run is steady. The 15.19% velocity gap is the unsteady field measured against that steady reference, not a fully developed profile error. The sampled pressure drop is already within 0.572% of the imposed drop.

Box re-run for cross-check: gpu7/vCFD master `de5b189`, on a scratch copy (`/workspace/case1_rerun/channel1`), because this version writes `validation.json` into the case. Script: `analysis/run_compare_to_analytical.py`. Output: `analysis/compare_to_analytical_rerun.json`. The default-window result matches the voice-run JSON in all 113 leaf values except `data.validation_path`.

| Window | u_max numerical | from centerline 1.9138 | profile max abs error | dp sampled (Pa, scaled to L = 10) | dp analytical | dp rel. error |
| --- | --- | --- | --- | --- | --- | --- |
| 8–9 m (default, voice-run JSON) | 1.6230522 | 15.19% | 0.271612 | 1.52227 | 1.53103 | 0.572% |
| 8–9.5 m | 1.6230633 | 15.19% | 0.271605 | 1.52224 | 1.53103 | 0.574% |
| 5–10 m | 1.6230721 | 15.19% | 0.271713 | 1.52266 | 1.53103 | 0.547% |
| 0–10 m | 1.6230721 | 15.19% | 0.273217 | 1.53000 | 1.53103 | 0.067% |

The tool's pressure drop is the window gradient scaled to the full length L. Profile errors in the tool are relative to the 1.9137875 m/s centerline (`rel_error_normalization: centerline_velocity`).

## Settings as run

- Domain x [0, 10], y [−0.5, 0.5] (H = 1 m), z [0, 0.1]
- `blockMesh` 100 × 10 × 1, uniform grading; 1000 cells, 2222 points (owner header)
- Patches: top/bottom wall, inlet/outlet patch, front/back empty
- nu = 0.01
- Inlet: p `fixedValue` 1.53103 (kinematic); U `pressureNormalInletOutletVelocity`, value (0 0 0). A `totalPressure` inlet (`p0` 2.025) is commented out
- Outlet: p `fixedValue` 0; U `zeroGradient`. Walls no-slip. Front/back empty
- `icoFoam` transient, PISO, `nCorrectors` 1, `nNonOrthogonalCorrectors` 0, `pRefCell` 0, `pRefValue` 0
- `startTime` 0, `endTime` 20, `deltaT` 0.05 (400 time steps); `writeControl` runTime, `writeInterval` 1, `purgeWrite` 0
- Schemes: `ddt` Euler; `grad` Gauss linear; `div(phi,U)` Gauss linear; `laplacian` Gauss linear orthogonal
- Solvers: p GAMG tol 1e-6 relTol 0.01 (`pFinal` relTol 0); U PBiCG/DILU tol 1e-8
- `controlDict` functions: `minmaxdomain` (`fieldMinMax`, ran) and `inMassFlow`, `outMassFlow`, `inPre`, `outMax` (type `surfaceRegion`)

OpenFOAM 2506 does not know function type `surfaceRegion`. The log contains 4 `Unknown function type surfaceRegion` warnings. Those four objects produced no output. The log also contains 5 `functionObjectLibs` instead of `libs` IOWarnings (deprecated keyword), one for each function object including `minmaxdomain`. They are unchanged in this record. See Follow-up.

`analysis/fieldMinMax.dat` is the `minmaxdomain` output. At every written time its U min and U max are the same vector, located at (0.05, −0.45, 0.05). At t = 20 that vector is (0.34167897, 0.00010920771, 0), and p runs from 0 at the outlet boundary to 1.53103 at the inlet boundary. Velocity ranges in this note come from the field samples, not from that U min/max pair.

## Dictionaries

No deviations. The SHA-256 of every committed file (`system/*`, `constant/transportProperties`, `0/U`, `0/p`, `README.FIRST`, `README.md`, `case.yaml`, `gnuplot/*`, `python/*`) matched between `cases/projects/laminar-pipe-flow-case1` and `cases/workspace/channel1` at collection. See `analysis/sha256_settings_compare.csv`.

The only difference is the committed placeholder `constant/polyMesh/.gitkeep`, which is absent in the run because `blockMesh` wrote the mesh there.

The run added time directories 1..20, `constant/polyMesh/*`, `postProcessing/`, `VTK/`, `channel1.foam`, `vcfd.json`, and `validation.json`. Those field, mesh, and VTK files are not in this folder. The voice-run `validation.json` is.

At collection, `case.yaml` in both the project and the workspace still said `status: inputs imported, not yet run`. This results record changes the project status. The CSV is the collection-time comparison, so its hashes of `README.md` and `case.yaml` are the pre-record files.

## Time stepping

Ran from t = 0 to t = 20 (`endTime` reached). 400 time steps. Final time directory 20 (`20/uniform/time`: index 400, `deltaT` 0.05).

Written time directories: 0, 1, 2, …, 20.

Courant number: max over the run 0.8109 (at t = 20). At t = 20, mean 0.5560, max 0.8109.

Final (t = 20) initial residuals:

| Field | Initial residual |
| --- | --- |
| Ux | 1.0278446e-03 |
| Uy | 1.8290429e-03 |
| p | 1.8541697e-06 |

Cumulative continuity error at t = 20: 3.3239033e-07.

The residuals are still large because the solution is changing in time. Steady state was not reached:

| t (s) | 1 | 5 | 10 | 12 | 14 | 15 | 16 | 17 | 18 | 19 | 20 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| outlet mean Ux | 0.1331 | 0.5150 | 0.8157 | 0.9001 | 0.9696 | 0.9995 | 1.0267 | 1.0514 | 1.0739 | 1.0943 | 1.1128 |
| outlet max Ux | 0.1525 | 0.7010 | 1.1641 | 1.2946 | 1.4018 | 1.4481 | 1.4902 | 1.5283 | 1.5630 | 1.5945 | 1.6231 |

Full precision is in `analysis/steadiness.csv` (t = 20 outlet mean 1.112838261, outlet max 1.6230721).

| Comparison | Max absolute difference |
| --- | --- |
| \|U(19) − U(20)\| | 0.0293 |
| \|U(15) − U(20)\| | 0.1785 |
| \|p(19) − p(20)\| | 0.00037 |

The per-second increments of the outlet mean shrink by a factor of about 0.909 each second (0.0204 from 18 to 19, 0.0185 from 19 to 20). A rough extrapolation that keeps that ratio gives a remaining increase of about 0.185, so a steady outlet mean of about **1.298 m/s** (about 1.30 m/s). That assumes the ratio stays constant. It is an estimate, not a computed steady result.

Pressure is nearly stationary while the velocity is not. Per-step Courant numbers, residuals, and continuity: `analysis/timesteps.csv`.

## Outlet profile at t = 20

References used by `analysis/validate_channel.py` and `analysis/pressure_driven_analysis.py`:

- (A) imposed-pressure fully developed steady state: U_mean = 1.275858, peak 1.913788, dp/dx = −0.153103, Re 127.59
- (B) the computed mean velocity at t = 20: U_mean = 1.112838, Re_H = 111.28, parabola peak 1.66926
- (C) design point: U_mean = 1, peak 1.5, dp/dx = −0.12, Re 100

Outlet mean Ux **1.112838 m/s**, Re_H **111.28**. Inlet-column mean 1.112667. That is +11.3% vs the design 1 m/s and −12.8% vs reference A.

Outlet patch, `zeroGradient`, so the values are the adjacent cell values (x = 9.95 cell column).

| y (m) | Ux case1 | parabola, computed mean (B), peak 1.66926 | parabola, imposed dp (A), peak 1.91379 | parabola, design (C), peak 1.5 | Ux case0 |
| --- | --- | --- | --- | --- | --- |
| −0.45 | 0.336231 | 0.317159 | 0.363620 | 0.285 | 0.294269 |
| −0.35 | 0.860837 | 0.851321 | 0.976032 | 0.765 | 0.764983 |
| −0.25 | 1.245834 | 1.251943 | 1.435341 | 1.125 | 1.117808 |
| −0.15 | 1.498218 | 1.519024 | 1.741547 | 1.365 | 1.352789 |
| −0.05 | 1.623072 | 1.652565 | 1.894650 | 1.485 | 1.470156 |
| 0.05 | 1.623072 | 1.652565 | 1.894650 | 1.485 | 1.470156 |
| 0.15 | 1.498218 | 1.519024 | 1.741547 | 1.365 | 1.352789 |
| 0.25 | 1.245834 | 1.251943 | 1.435341 | 1.125 | 1.117808 |
| 0.35 | 0.860837 | 0.851321 | 0.976032 | 0.765 | 0.764983 |
| 0.45 | 0.336231 | 0.317159 | 0.363620 | 0.285 | 0.294269 |

- Outlet max Ux **1.623072**
  - vs (B) peak 1.66926: **−2.77%**. Max abs error 0.02949 (1.77% of that peak); L2 1.55%
  - vs (A) peak 1.91379: −15.19%. Max abs error 0.27158 (14.19% of that peak). This matches the tool
  - vs (C) peak 1.5: +8.20%
- Shape: max/mean = 1.4585, against 1.4706 for the exact discrete solution on the 10-cell mesh and 1.4702 for case 0. The profile is slightly flatter than fully developed, as expected while the core is still accelerating. The profile is already nearly the same at the inlet: inlet-column max 1.6137, mean 1.1127

CSV: `analysis/outlet_profile_refs.csv`, `analysis/outlet_profile.csv`, `analysis/profile_x9.95_cells.csv`. Structured field comparison: `analysis/validation.json` (this is the box field comparison, not the voice-run tool JSON).

## Pressure

The pressure field settled early. The developed-region gradient is close to the imposed fully developed gradient. Relative to the gradient that would balance the *current* mean velocity, it is steeper, which is consistent with the fluid still accelerating.

- Inlet patch p (`fixedValue`) 1.53103
- First cell column (x = 0.05) mean p 1.52231
- Last cell column (x = 9.95) mean p 0.00761
- Local dp/dx is about −0.155 near the inlet and −0.1522 near the outlet

Developed-region gradient (linear fit of column-mean p):

| Fit range | slope | vs (A) −0.153103 | vs (B) −0.133541 | vs (C) −0.12 |
| --- | --- | --- | --- | --- |
| x ≥ 5 | −0.152258 | −0.55% | +14.02% | +26.9% |
| x ≥ 7 | −0.152228 | −0.57% | +13.99% | |
| x ≥ 8 | −0.152221 | −0.58% | +13.99% | |
| x ≥ 0 | −0.152686 | −0.27% | +14.34% | |

The developed gradient (x ≥ 5, −0.15226) is −0.55% from the imposed −0.153103. Divided by 12·ν/H² it supports a steady mean of 1.2688 m/s. The current mean is 1.1128, so the difference is carried by ∂u/∂t.

History: the x ≥ 5 slope was already −0.1529 at t = 1 and stayed between −0.1519 and −0.1529 throughout, while the mean rose from 0.13 to 1.11 (`analysis/history.csv`).

## Comparison with case 0

Case 0 is the velocity-inlet run (U = 1), steady at t = 20. Same mesh, same `icoFoam` settings, OpenFOAM 2506 in Docker.

| Quantity at t = 20 | case 0 | case 1 |
| --- | --- | --- |
| Steady at t = 20? | yes (max \|dU\| 19→20 about 3e-7) | no (max \|dU\| 19→20 = 0.0293) |
| Outlet mean Ux | 1.000001 | 1.112838 (still rising) |
| Outlet max Ux | 1.470156 | 1.623072 (still rising) |
| Inlet p / first-column mean p | 1.53102 (zeroGradient inlet, result of U = 1) | 1.53103 imposed / 1.52231 |
| Raw inlet-to-outlet dp | 1.5310 | 1.53103 imposed |
| Developed gradient x ≥ 5 | −0.11889 (−0.92% vs −0.12) | −0.15226 (−0.55% vs −0.153103) |
| Shape max/mean | 1.4702 | 1.4585 |

Case 1 applies the same inlet pressure that case 0 developed (1.53103 vs 1.53102). At t = 20 it has not yet reached a steady state. Its pressure gradient is close to the full imposed gradient, not to case 0's developed −0.11889. The eventual steady mean should be above 1, near 1.27–1.30, not 1. The outlet mean passed 1.0 near t = 15, so a reading of "~1 m/s, Re ~100" holds only transiently.

## ParaView export

On the Mac: `/Users/richardcasey/vCFD/cases/workspace/channel1/channel1.foam` (empty marker, 15:15:12 MST), `VTK/` (`channel1.vtm.series`; 43 entries in `VTK/`), and `/Users/richardcasey/vCFD/cases/workspace/channel1_paraview.zip` (1,527,459 bytes, 283 entries, sha256 `cf9205c6f25e09be68837d83681d9c294e8b50b555d9eb39810cff57ca8594da`, zip test OK). The zip holds the dictionaries, `polyMesh`, time dirs, `postProcessing/`, and `VTK/`. It does not hold `validation.json`. The zip and VTK trees are not in Git.

## What this folder holds

| File | Role |
| --- | --- |
| `RESULTS.md` | This write-up |
| `validation.json` | Voice-run `compare_to_analytical` result, byte-identical to the case file |
| `log.icoFoam` | Solver stdout for job `369f674a0706` |
| `job.json` | Job record |
| `vcfd.json` | Workspace case metadata |
| `analysis/run_compare_to_analytical.py` | Box re-run of `compare_to_analytical` at `de5b189` |
| `analysis/compare_to_analytical_rerun.json` | That re-run, default window and three extra windows |
| `analysis/validate_channel.py` | Script that wrote the field comparison |
| `analysis/validate_channel.stdout.txt` | Stdout of that script |
| `analysis/validation.json` | Structured field comparison (not the voice-run tool JSON) |
| `analysis/pressure_driven_analysis.py` | Pressure-driven reference comparison |
| `analysis/pressure_driven_analysis.json` | That comparison |
| `analysis/steadiness.py` | Outlet history and field differences |
| `analysis/steadiness.csv` | Outlet mean and max by written time |
| `analysis/history.csv` | Mean velocity and developed gradient by time |
| `analysis/outlet_profile.csv` | Outlet Ux samples |
| `analysis/outlet_profile_refs.csv` | Outlet Ux against references A, B, C and case 0 |
| `analysis/profile_x9.95_cells.csv` | x = 9.95 cell-column profile |
| `analysis/timesteps.csv` | Per-step Courant number, residuals, continuity |
| `analysis/sha256_settings_compare.csv` | Project vs workspace dictionary hashes at collection |
| `analysis/fieldMinMax.dat` | `minmaxdomain` output |

`analysis/validate_channel.py` reads the mesh from a sibling `cases/workspace/channel1` layout used during collection. The mesh is not committed, so the script is the record of the calculation.

Root `.gitignore` ignores every `results/` directory. `cases/projects/.gitignore` treats a path segment that starts with a digit as a solved time directory, which also matches `2026-12-16_voice_run`. Both files have a negation for this folder only. `VTK/`, `postProcessing/`, `*.log`, `*.zip`, and solved time directories stay ignored. The solver log is committed as `log.icoFoam` so `*.log` does not exclude it.

## Missing from the run directory

- No `blockMesh` or `checkMesh` logs were found (no `log.*` files in the case; `.vcfd/jobs` holds only the `icoFoam` job `369f674a0706`). Mesh quality metrics are therefore not available. The mesh is evidenced by `polyMesh` (1000 cells) only.
- The tutorial `surfaceRegion` monitors did not run, so their mass-flow and pressure output is absent.
- The steady mean of about 1.30 m/s is an extrapolation, not a computed steady result.
- Whether the voice agent itself noticed the non-steady state is unknown. Only the saved tool output is on disk.

## Follow-up

These items are recorded here and are not changed in this project.

- Rerun with a longer `endTime`, well past 20, and record that run before marking the case validated. The t = 20 field is still accelerating.
- `compare_to_analytical` assumes steady fully developed flow from the imposed pressure drop and does not check steadiness. A later change could warn when the field is still changing, so a 15% centerline gap is not read as a profile error.
- The four tutorial `surfaceRegion` function objects (`inMassFlow`, `outMassFlow`, `inPre`, `outMax`) are unknown in OpenFOAM v2506. The solver logged warnings and wrote no output from them. This record does not change `system/controlDict`.
- `controlDict` still uses the deprecated `functionObjectLibs` keyword. OpenFOAM 2506 logged five IOWarnings asking for `libs` instead. This record does not change `system/controlDict`.
- No mesh logs were kept for this run.
