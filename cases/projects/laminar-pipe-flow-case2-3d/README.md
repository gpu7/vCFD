# laminar-pipe-flow-case2-3d

Full 3D circular straight pipe at the same Reynolds number as `laminar-pipe-flow-case2`. The dictionaries are the case inputs. The 17 December 2026 voice run is recorded under Results.

`laminar-pipe-flow-case2` is a 2D planar channel (height H = 1.0 m, front and back `empty`, centerline 1.5 × U_mean). This project is a circular pipe of diameter D = 1.0 m. The wall is one `wall` patch. There is no wedge, no `empty` patch, and no symmetry plane. The analytic check is Hagen–Poiseuille, centerline = 2 × U_mean.

## Geometry and mesh

Axis along x. Radius R = 0.5 m, diameter D = 1.0 m, length L = 10 m (x from 0 to 10).

`system/blockMeshDict` is a five-block O-grid, all hex, `simpleGrading (1 1 1)`. It sets `scale 1`. OpenFOAM 2506 warns if that entry is still named `convertToMeters`. The inner square has half-side 0.25 m, so its corners sit at r = sqrt(0.125) ≈ 0.354 m. Those corners are scaled onto the circle r = 0.5 m. Arc edges pass through the cardinal points (0, ±0.5) and (±0.5, 0), so the wall is the circle rather than the chord.

| Item | Value |
| --- | --- |
| x | 0 to 10 m |
| Radius R | 0.5 m |
| Diameter D | 1.0 m |
| Blocks | 5 (core plus four outer) |
| Core | 10 × 10 |
| Outer blocks | 10 along the side, 10 radial |
| Axial cells | 100 |
| Cells per cross-section | 500 |
| Total cells | 50,000 |
| Inlet, outlet | `patch` |
| Wall | `walls` (`wall`), the four outer arcs |

The core cell nearest the axis is centred at y = z = ±0.025 m, so r = 0.035355 m. The analytic speed there is u = 2 (1 − (0.035355 / 0.5)²) ≈ 1.990 m/s. A perfect field will not show 2.0 m/s in a cell.

## Reynolds number

`constant/transportProperties` keeps `nu = 0.01` m²/s. `constant/turbulenceProperties` keeps `simulationType laminar`. Inlet velocity is (1 0 0) m/s.

case2 uses Re_H = U_in H / nu with H = 1.0 m. This pipe uses Re_D = U_in D / nu with D = 1.0 m. Both are 100.

## Analytic reference

Fully developed laminar pipe flow, bulk speed U_mean = 1.0 m/s:

- u_max = 2 U_mean = 2.0 m/s
- u(r) = 2 (1 − (r / 0.5)²)
- kinematic dp/dx = −8 nu U / R² = −0.32 per metre
- developed drop over 10 m = 3.2, which is 3.2 Pa at density 1 kg/m³

The hydrodynamic entry length is about 0.05 Re D = 5 m. Compare in the window x = 8 m to 9 m, downstream of that entry. The comparison uses the pressure gradient inside the window, not the inlet-to-outlet drop, because the inlet includes entry losses.

## Solver

Copied from case2: laminar `simpleFoam`, `endTime 1000`, `deltaT 1`, `writeInterval 10`, SIMPLE `residualControl` 1e-4, relaxation p 0.3 and U 0.7. `fvSchemes` still uses an orthogonal Laplacian, as in the planar channel. The O-grid is not orthogonal; `nNonOrthogonalCorrectors` is 1. `decomposeParDict` is the same 4-subdomain Scotch file and is not used by a serial run.

OpenFOAM 2506 still reads this `controlDict`. It warns that `functionObjectLibs` is an old name for `libs`, and it does not know the `surfaceRegion` function type, so the inlet and outlet sums are skipped. `fieldMinMax` still runs. `fvSolution` still says `PBiCG`; 2506 solves that as `DILUPBiCG`. Those dictionaries are unchanged from case2.

Cell centres for the analytic check are computed from `constant/polyMesh` (or read from a `C` field if one is present). No function object writes cell centres.

## Run from the MCP tools

Use a workspace name such as `pipe3d`. Do not call `set_pipe_parameters`; that tool would replace this O-grid with a wedge.

1. `create_case` with `name` `pipe3d`, `project` `laminar-pipe-flow-case2-3d`. Leave `template` unset.
2. `generate_mesh`. Expect about 50,000 cells.
3. `check_mesh`.
4. `start_solver` with `case_name` only.
5. `get_job_status` until the job is finished.
6. `summarize_results`.
7. `compare_to_analytical` with `case_name` only. The default sample window is 8 m to 9 m. This is the Hagen–Poiseuille check, centerline = 2 × mean.
8. `export_for_paraview`.

## ParaView

Open the case foam file. Take an axial slice whose plane contains the pipe axis (for example the plane z = 0) and look at Ux. Take a cross-section slice at x = 9 and contour Ux. Plot Ux against r = sqrt(y² + z²) on that slice and compare with u(r) = 2 (1 − (r / 0.5)²).

## Results

### Voice run 2026-12-17

Voice run on 17 December 2026. Full write-up: [`results/2026-12-17_voice_run/RESULTS.md`](results/2026-12-17_voice_run/RESULTS.md).

The solve ran in `cases/workspace/pipe3d`. OpenFOAM 2506 ran in Docker (`simpleFoam`, `opencfd/openfoam-default:2506`) and converged in 126 iterations (`residualControl` 1e-4). ExecutionTime was 35.54 s. ClockTime was 36 s.

`compare_to_analytical` wrote `validation.json` at 10:15 MST. `validating` is true and `openfoam_mode` is docker. Over the 8–9 m window (5,000 of 50,000 cells) the numerical max velocity is 1.97272 m/s against the Hagen–Poiseuille centerline 2.0 m/s (1.36% low). The nearest cell centres are 0.035 m off axis, where the analytic speed is 1.99 m/s, so part of that gap is sampling. Mean absolute profile error is 0.01866 m/s. Max absolute profile error is 0.06914 m/s (3.46% of centerline). The sampled pressure drop is 3.2956 Pa against 3.2 Pa (+2.99%). Sampled dp/dx is −0.32956 per metre against −0.32. Cross-section pressure means are volume-weighted. Cell centres come from `polyMesh`. Density is 1 kg/m³.

The first compare call failed with "missing pipe parameters" because the MCP server had not been restarted after PR #51. `vcfd.json` still has empty `parameters`. After a restart at 10:12 MST the call succeeded. The tool returned every window cell (the saved file is 1,063,639 bytes; the voice response was about 1.5 MB) and the voice agent looped on that payload, so these numbers were read from `validation.json`. A separate change makes that response compact. This record does not change the tool.

### GPU campaign 2026-12-23

Full write-up: [`results/2026-12-23_gpu_campaign/RESULTS.md`](results/2026-12-23_gpu_campaign/RESULTS.md). Figures: [`axial_ux.png`](results/2026-12-23_gpu_campaign/axial_ux.png), [`outlet_ux.png`](results/2026-12-23_gpu_campaign/outlet_ux.png), [`timing.svg`](results/2026-12-23_gpu_campaign/timing.svg).

Live solves ran on EC2 `openfoam-gpu` (`g4dn.xlarge`, Tesla T4, `vcfd-openfoam-cuda:v2506`). Headline speedup is CPU+GPU vs 4-rank parallel CPU: 2.22x at 50k, 2.39x at 100k, 1.87x at 300k (5.18x vs serial at 300k). Developed Hagen–Poiseuille drop stayed within +3.0% of 3.2 Pa. CPU vs GPU agreement was below 1e-6 relative. GPU offload was confirmed. 1M was skipped because the 300k serial solve exceeded the 10 minute target.

## Campaign harness

The guarded CPU vs CPU+GPU campaign uses this project as Case Study #1. The committed `controlDict` and `fvSolution` stay the CPU defaults (GAMG / PBiCG, `endTime` 1000, 50,000-cell O-grid). `controlDict.gpu` and `fvSolution.gpu` are the petsc4Foam CUDA copies with `endTime` 2000 so a GPU run can converge. The harness copies the case into `cases/workspace/`, scales the same O-grid through about 100k, 300k, and 1M cells, and does not edit the committed CPU dictionaries. See [docs/campaign-benchmark.md](../../../docs/campaign-benchmark.md). The smoke project `laminar-pipe-flow-case2-3d-gpu` still stops at iteration 20 and is not a benchmark.

## Improvement campaign follow-ups

December 2026 professor review follow-ups are separate approved public-demo projects. They do not change this project's dictionaries: [`laminar-pipe-flow-case2-3d-r1-tight`](../laminar-pipe-flow-case2-3d-r1-tight/README.md), [`r2-corrected`](../laminar-pipe-flow-case2-3d-r2-corrected/README.md), [`r3-coarse`](../laminar-pipe-flow-case2-3d-r3-coarse/README.md), [`r4-medium`](../laminar-pipe-flow-case2-3d-r4-medium/README.md), [`r5-fine`](../laminar-pipe-flow-case2-3d-r5-fine/README.md), [`r6-parabolic`](../laminar-pipe-flow-case2-3d-r6-parabolic/README.md).

## Status

Run completed and validated 2026-12-17 (voice run; compare_to_analytical validating). GPU campaign 2026-12-23 recorded 50k, 100k, and 300k CPU and GPU timings. See Results. Solved time directories, VTK, and solver logs stay in `cases/workspace/` and are not part of this project. Records: [`results/2026-12-17_voice_run/`](results/2026-12-17_voice_run/RESULTS.md), [`results/2026-12-23_gpu_campaign/`](results/2026-12-23_gpu_campaign/RESULTS.md).

- `2026-12-25` `voice_run`: [`results/2026-12-25_voice_run/RESULTS.md`](results/2026-12-25_voice_run/RESULTS.md)

- `2026-12-25` `pipe3d_roundtrip3_gpu_v2`: [`results/2026-12-25_pipe3d_roundtrip3_gpu_v2/RESULTS.md`](results/2026-12-25_pipe3d_roundtrip3_gpu_v2/RESULTS.md)

- `2026-12-30` `r1_tight`: [`results/2026-12-30_r1_tight/RESULTS.md`](results/2026-12-30_r1_tight/RESULTS.md)

- `2026-12-30` `r2_corrected`: [`results/2026-12-30_r2_corrected/RESULTS.md`](results/2026-12-30_r2_corrected/RESULTS.md)

- `2026-12-30` `r3_coarse`: [`results/2026-12-30_r3_coarse/RESULTS.md`](results/2026-12-30_r3_coarse/RESULTS.md)

- `2026-12-30` `r4_medium`: [`results/2026-12-30_r4_medium/RESULTS.md`](results/2026-12-30_r4_medium/RESULTS.md)

- `2026-12-30` `r5_fine`: [`results/2026-12-30_r5_fine/RESULTS.md`](results/2026-12-30_r5_fine/RESULTS.md)

- `2026-12-30` `r6_parabolic`: [`results/2026-12-30_r6_parabolic/RESULTS.md`](results/2026-12-30_r6_parabolic/RESULTS.md)
