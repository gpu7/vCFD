# laminar-pipe-flow-case2-3d — voice run 2026-12-17

Validation evidence for the full 3D circular pipe (`simpleFoam`, laminar, Re_D = 100). Collected from the owner's Mac on 17 December 2026. The live case was not modified for this collection.

The committed project was not run in place. The live run is `cases/workspace/pipe3d/` (`vcfd.json`: `"project": "laminar-pipe-flow-case2-3d"`, solver `simpleFoam`, geometry `circular_pipe_3d`, `parameters` `{}`).

`validation.json` in this folder is the file `compare_to_analytical` wrote during the voice run. It is byte-identical to `cases/workspace/pipe3d/validation.json` (1,063,639 bytes, sha256 `576df45111080aed8ffe82f9ad8a6d2bbab3694f4ef6b6eb03c01ee87373a75f`). It holds all 5,000 window cells. Every comparison number below is taken from that file or from the solver log. Nothing here was recomputed against the mesh; the mesh is not in this folder.

## Headline

- 50,000-cell five-block O-grid. Re 100, U_bulk 1 m/s, nu 0.01 m²/s, R 0.5 m, L 10 m.
- `simpleFoam` returned 0. `SIMPLE solution converged in 126 iterations` (`residualControl` 1e-4). ExecutionTime 35.54 s. ClockTime 36 s.
- Hagen–Poiseuille centerline 2.0 m/s (2 × mean). Numerical max 1.9727181 m/s, 1.36% below that centerline. The nearest cell centres are at r = 0.035355 m, where the analytic speed is 1.99 m/s, so part of the gap is sampling.
- Profile over x 8–9 m (5,000 cells): mean absolute error 0.018661 m/s, max absolute error 0.069142 m/s (3.46% of the 2.0 m/s centerline).
- Pressure: sampled windowed drop 3.295600 Pa vs 3.2 Pa analytical (+2.99%). dp/dx −0.329560 vs −0.32 per metre. Volume-weighted cross-section averages. Cell centres from `polyMesh`. Density 1.
- `validating` true. `openfoam_mode` docker.

## Run

| Item | Value |
| --- | --- |
| Case created (`vcfd.json` mtime) | Dec 17, 2026 10:00:01 MST |
| Solver job | `c0c27d8e756e` |
| Job state | finished, returncode 0 |
| Started | 10:00:15 MST (17:00:15 UTC) |
| Finished | 10:00:52 MST (17:00:52 UTC) |
| `compare_to_analytical` wrote `validation.json` | 10:15:41 MST |
| OpenFOAM | 2506 (Build `_615aae61-20250627`) |
| Exec | `simpleFoam` |
| Case path in the container | `/work/pipe3d` |
| Log clock | 17:00:16 UTC = 10:00:16 MST |
| Container host | `cf93b714ede1` |
| Image | `opencfd/openfoam-default:2506` (tag only; the job record has no digest) |

Job command, from `job.json`:

```text
docker run --rm -v /Users/richardcasey/vcfd/cases/workspace:/work opencfd/openfoam-default:2506 bash -lc "set -e; if [ -f /openfoam/bash.rc ]; then . /openfoam/bash.rc; elif [ -f /usr/lib/openfoam/openfoam2506/etc/bashrc ]; then . /usr/lib/openfoam/openfoam2506/etc/bashrc; fi; cd '/work/pipe3d'; 'simpleFoam'"
```

`log.simpleFoam` in this folder is that job's stdout, copied verbatim. There was no separate `log.simpleFoam` in the case directory. The log ends with `End`. The name is `log.simpleFoam` so root `.gitignore` `*.log` does not exclude it.

The voice session at about 10:00 MST called `create_case`, `generate_mesh`, `check_mesh`, `start_solver`, `summarize_results`, and `export_for_paraview`. This folder has the solver job and the later compare file. It does not have the mesh logs or the ParaView archive. See Missing.

## compare_to_analytical

PR #51 (`f120b33`, merged 09:53 MST) makes `compare_to_analytical` treat `geometry: circular_pipe_3d` as Hagen–Poiseuille flow and write the full result to `<case>/validation.json`. On the Mac the file is `/Users/richardcasey/vcfd/cases/workspace/pipe3d/validation.json`. `data.validation_path` is that path. `data.openfoam_mode` is `docker`. `success` is true. `job_id` is null.

The running server had not picked up PR #51 when the voice agent first called compare. `vcfd.json` `parameters` is still `{}`, which is what `create_case` stores. That first call failed with "missing pipe parameters" (the pre-#51 tool asks for `set_pipe_parameters` when it does not see pipe parameters). The owner restarted the MCP server at 10:12 MST. The call then succeeded, and `validation.json` was written at 10:15:41 MST.

The saved file is 1,063,639 bytes because `data.points` lists all 5,000 window cells (`r`, `u_numerical`, `u_analytical`, `abs_error`, `rel_error`). The voice tool response, with that payload, was about 1.5 MB. The voice agent looped on it, so the numbers in this note were read from `validation.json` rather than from the spoken reply. A separate change makes the tool response compact and is not part of this record.

Verbatim summary:

> Hagen–Poiseuille comparison for 'pipe3d' at time 126: mean velocity 1 m/s, centerline 2 m/s (2 x mean). Numerical max velocity 1.97272 m/s (1.36% from centerline). Pressure drop 3.296 Pa sampled, 3.2 Pa analytical (2.99% relative). Sampled x from 8 to 9 m. Density 1 kg/m³.

The summary rounds with the tool's own format. `1.97272` is the six-significant-figure form of `u_max_numerical` 1.9727181. `3.296` is the four-significant-figure form of `delta_p_sampled_pa` 3.2956000053156247. The 1.36% and 2.99% figures match `u_max_rel_error` 0.01364095 and `delta_p_rel_error` 0.02987500.

Warning: "No density in case.yaml. Kinematic pressure is reported in pascals at density 1 kg/m³."

| Item | Value |
| --- | --- |
| `validating` | true |
| `openfoam_mode` | docker |
| `laminar_ok` | true |
| `geometry` | circular_pipe_3d |
| Re | 100 |
| `u_bulk` | 1 m/s |
| `radius_m` / `diameter_m` | 0.5 / 1.0 |
| `u_centerline_analytical` | 2.0 m/s |
| `u_max_numerical` | 1.9727181 m/s |
| `u_max_rel_error` | 0.01364095 (1.36% from centerline) |
| `mean_abs_error` | 0.01866101009867006 m/s |
| `max_abs_error` | 0.06914230543866273 m/s |
| `max_rel_error` | 0.03457115, normalized by centerline velocity |
| `n_cells` / `n_cells_window` | 50000 / 5000 |
| Window | x 8–9 m (`window_dx` 0.9, cell centres `x_first` 8.05, `x_last` 8.95) |
| `cell_centres_source` | polyMesh |
| `pressure_average_weighted` | true |
| `delta_p_sampled_pa` | 3.2956000053156247 |
| `delta_p_analytical_pa` | 3.2 |
| `delta_p_abs_error_pa` | 0.09560000531562451 |
| `delta_p_rel_error` | 0.02987500166113266 (2.99%) |
| `dpdx_sampled_kinematic` | −0.3295600005315625 per metre |
| `dpdx_analytical_kinematic` | −0.32 per metre |
| `density` | 1 |

## Profile

The analytic profile is u(r) = 2 (1 − (r / 0.5)²). The tool samples each cell at its own centre. It does not pretend a cell holds the centerline value.

The core cells nearest the axis are centred at r = 0.035355339059327376 m (the project mesh note: y = z = ±0.025 m). Analytic speed there is 1.99 m/s, not 2.0. In the window, the fastest cell is one of those:

| | r (m) | Ux numerical | Ux analytic at that r |
| --- | --- | --- | --- |
| Fastest cell | 0.035355339 | 1.9727181 | 1.99 |
| Slowest of those core cells | 0.035355339 | 1.9726331 | 1.99 |

Against the centerline 2.0 m/s the fastest cell is 0.02728 m/s low (1.36%). Against the analytic value at the same cell centre it is 0.01728 m/s low (0.86% of the 2.0 m/s centerline). The other 0.010 m/s is the analytic drop from the axis to r = 0.035 m. Part of the 1.36% gap is sampling.

The largest absolute error in the window is not at the axis. It is at r = 0.376283 m, where the numerical speed is 0.936430 m/s and the analytic speed is 0.867288 m/s. The numerical value is 0.069142 m/s higher. Divided by the 2.0 m/s centerline (`rel_error_normalization: centerline_velocity`) that is 3.46%. Mean absolute error over the 5,000 cells is 0.018661 m/s.

`data.radial_bins` averages those cells in ten radial bands. `u_analytical` is the analytic speed at `r_mean`. `n_cells` sums to 5,000. The table rounds `r_mean` and the two speeds to six digits. The full values are in `validation.json`.

| r_mean (m) | n_cells | u_mean numerical | analytic at r_mean |
| --- | --- | --- | --- |
| 0.035355 | 40 | 1.972665 | 1.990000 |
| 0.079057 | 80 | 1.933154 | 1.950000 |
| 0.130513 | 200 | 1.846017 | 1.863731 |
| 0.182224 | 200 | 1.717818 | 1.734356 |
| 0.229245 | 280 | 1.562222 | 1.579574 |
| 0.279182 | 560 | 1.352216 | 1.376461 |
| 0.327596 | 760 | 1.132633 | 1.141445 |
| 0.376055 | 1040 | 0.877595 | 0.868662 |
| 0.425989 | 880 | 0.556315 | 0.548269 |
| 0.473398 | 960 | 0.201616 | 0.207154 |

The inner bands sit a little below the analytic profile. The outer bands (r about 0.38 to 0.45) sit a little above it. That outer excess is the 3.46% maximum.

## Pressure

The tool's pressure drop is the window gradient scaled to the full length L, not the inlet-to-outlet drop. `dpdx_sampled_kinematic` is (p at the last window station − p at the first) / `window_dx`. Times L / `window_dx` that slope is `delta_p_sampled_pa`:

(−0.3295600005315625) × 10 m = −3.295600 Pa over the pipe, reported as a 3.295600 Pa drop. Analytical dp/dx is −8 × nu × U / R² = −0.32 per metre, and 0.32 × 10 m = 3.2 Pa. Relative error (3.2 − 3.295600) / 3.2 in magnitude is 2.9875%, which the summary prints as 2.99%.

Cross-section means are volume-weighted (`pressure_average_weighted` true). Cell centres come from `constant/polyMesh` (`cell_centres_source` polyMesh). Density is 1, so the kinematic drop is reported in pascals.

`fieldMinMax` at iteration 126 is a different number. Its cell minimum of p is 0 at (10, 0.225, 0.225), on the outlet. Its cell maximum of p is 4.4201781 at (0.05, −0.37346, −0.31782), an inlet cell. That cell range includes the entry and is not the windowed cross-section mean the tool compares.

## Convergence

`SIMPLE solution converged in 126 iterations`. The log has `Time = 1` through `Time = 126` with no gaps. Final time is 126. `endTime` is 1000; the solver stopped on `residualControl` 1e-4, not on `endTime`.

Final (iteration 126) initial residuals, all below 1e-4:

| Field | Initial residual |
| --- | --- |
| Ux | 3.1189207e-05 |
| Uy | 9.7286457e-05 |
| Uz | 9.7286545e-05 |
| p | 1.1232729e-05 |

The second pressure solve at iteration 126 has initial residual 6.0860691e-07 and 0 iterations. Cumulative continuity error at 126: 9.5193323e-07.

`ExecutionTime = 35.54 s`. `ClockTime = 36 s`. The job record spans 10:00:15.480 to 10:00:52.577 MST (37.1 s), which includes starting the container. The solver's own wall clock is the 36 s ClockTime.

The log solves U with `DILUPBiCG`. The case `fvSolution` still says `PBiCG`; OpenFOAM 2506 runs that as `DILUPBiCG`. This record does not change `fvSolution`.

## Settings as run

Taken from the committed project and from `vcfd.json`. The evidence bundle's copies of `README.md` and `case.yaml` matched the project as committed in PR #51. The bundle did not include `system/` or `constant/`, so this note does not re-hash those dictionaries.

- Domain x [0, 10], radius 0.5 m, diameter 1.0 m. Five-block O-grid, 100 axial × 500 per cross-section, 50,000 cells. One `walls` patch. No wedge, empty, or symmetry patch.
- nu = 0.01. Inlet U = (1 0 0). Re_D = U D / nu = 100. Laminar.
- `simpleFoam` steady. `endTime` 1000, `deltaT` 1, `writeInterval` 10. SIMPLE `residualControl` on p and U 1e-4. Relaxation p 0.3, U 0.7. `nNonOrthogonalCorrectors` 1.
- `vcfd.json` `parameters` is `{}`. Geometry is `circular_pipe_3d` on the project `case.yaml`, which is what the restarted tool reads. `set_pipe_parameters` was not part of this run and would replace the O-grid with a wedge.

`controlDict` functions: `minmaxdomain` (`fieldMinMax`, `mode component`, ran) and `inMassFlow`, `outMassFlow`, `inPre`, `outMax` (type `surfaceRegion`).

OpenFOAM 2506 does not know function type `surfaceRegion`. The log contains 4 `Unknown function type surfaceRegion` warnings, one for each of those four objects. They produced no output. The log also contains 5 `functionObjectLibs` instead of `libs` IOWarnings, one per function object (`minmaxdomain`, `inMassFlow`, `outMassFlow`, `inPre`, `outMax`). They are unchanged in this record.

## fieldMinMax

`fieldMinMax.dat` is the `minmaxdomain` output. `mode` is `component`. At iteration 126 the log reports:

- min(U) = (1.0018648, −0.1394360, −0.1789592) in cell 10005 at (0.05, 0.278164, 0.321636)
- max(U) = (1.0345267, 0.1222061, 0.1616746) in cell 30003 at (0.05, −0.258302, −0.295677)
- min(p) = 0 at (10, 0.225, 0.225)
- max(p) = 4.4201781 at (0.05, −0.373462, −0.317816)

Both U samples are inlet cells (x = 0.05). The reported max vector is not the developed axial peak. The axial maximum in the 8–9 m window is the `compare_to_analytical` value 1.9727181 m/s.

## What this folder holds

| File | Role |
| --- | --- |
| `RESULTS.md` | This write-up |
| `validation.json` | Voice-run `compare_to_analytical` result, byte-identical to the case file, including all 5,000 points |
| `log.simpleFoam` | Solver stdout for job `c0c27d8e756e` |
| `job.json` | Job record |
| `vcfd.json` | Workspace case metadata |
| `fieldMinMax.dat` | `minmaxdomain` output |

Root `.gitignore` ignores every `results/` directory, and it ignores `*.log`. `cases/projects/.gitignore` treats a path segment that starts with a digit as a solved time directory, which also matches `2026-12-17_voice_run`. Both files have a negation for this folder only. `VTK/`, `postProcessing/`, `*.log`, `*.zip`, and other `results/` paths stay ignored. The solver log is committed as `log.simpleFoam` so `*.log` does not exclude it. `*.json` is not ignored; `validation.json` is committed verbatim.

## Missing from the evidence bundle

- No `blockMesh` or `checkMesh` log. The 50,000 cell count is `data.n_cells` from `validation.json`, which matches the O-grid in the project. Mesh quality (non-orthogonality, skewness) is not in this folder.
- No ParaView zip, `VTK/`, or `.foam` file. The voice session included `export_for_paraview`. The export path and checksum are not in this record.
- No saved text of the failed first compare call. The failure is the owner's account of the session: the server had not been restarted after PR #51, and the call reported missing pipe parameters. The successful call is the `validation.json` in this folder.
- Solved time directories and `constant/polyMesh` are not committed.

## Follow-up

These items are recorded here and are not changed in this project.

- `compare_to_analytical` returns every window cell. On this mesh that is 5,000 points and a response of about 1.5 MB, which made the voice agent loop. A separate change makes the response compact. This record does not change `src/`.
- The four `surfaceRegion` function objects are unknown in OpenFOAM v2506. The solver logged warnings and wrote no output from them. This record does not change `system/controlDict`.
- `controlDict` still uses the deprecated `functionObjectLibs` keyword. OpenFOAM 2506 logged five IOWarnings asking for `libs` instead. This record does not change `system/controlDict`.
- No mesh logs were in the evidence bundle.
