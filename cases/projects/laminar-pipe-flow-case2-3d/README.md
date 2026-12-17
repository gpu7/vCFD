# laminar-pipe-flow-case2-3d

Full 3D circular straight pipe at the same Reynolds number as `laminar-pipe-flow-case2`. The dictionaries are inputs only. Status: inputs created, not yet run.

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

## Status

Inputs created, not yet run. Solved time directories, VTK, and logs stay in `cases/workspace/` and are not part of this project.
