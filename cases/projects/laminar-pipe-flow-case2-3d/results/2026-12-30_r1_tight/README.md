# laminar-pipe-flow-case2-3d-r1-tight

Run 1: tight convergence on the existing 50k mesh. Follow-up of Case Study #1 [`laminar-pipe-flow-case2-3d`](../laminar-pipe-flow-case2-3d/README.md) after the December 2026 professor review. Same physics, patches, and `circular_pipe_3d` geometry: D = 1 m, L = 10 m, nu = 0.01, Re = 100, laminar `simpleFoam`.

Keeps the existing 50,000-cell O-grid and the orthogonal Laplacian and snGrad schemes. Tightens SIMPLE residualControl to p 1e-7 and U 1e-8, solver tolerances to p 1e-9 and U 1e-10 with relTol 0, and raises endTime to 3000.

This project is an approved public demo. Create a workspace copy with `create_case` and `project` `laminar-pipe-flow-case2-3d-r1-tight`. Leave `template` unset. Do not call `set_pipe_parameters`. Do not edit dictionaries by voice.

## What this run changes

| Item | This project | Source Case Study #1 |
| --- | --- | --- |
| Mesh | 10/10/100, 50,000 cells | 10/10/100, 50,000 cells |
| Schemes and correctors | laplacian `Gauss linear orthogonal`, snGrad `orthogonal`, `nNonOrthogonalCorrectors 1` (same as the source case) | orthogonal, 1 corrector |
| residualControl | p 1e-7, U 1e-8 | 1e-4 |
| Solver tolerance | p 1e-9, U 1e-10, relTol 0 | p 1e-6, U 1e-8 |
| endTime | 3000 | 1000 (CPU) / 2000 (GPU copy) |
| Inlet U | uniform `fixedValue (1 0 0)` | uniform (1 0 0) |

`system/controlDict` and `system/fvSolution` stay the CPU path (GAMG / PBiCG). `system/controlDict.gpu` and `system/fvSolution.gpu` keep the petsc4Foam CUDA solvers, with the same endTime, tolerances, correctors, and function objects.

## Mesh

Five-block O-grid, axis along x, R = 0.5 m. Core 10 × 10, each outer block 10 tangential × 10 radial, 100 axial. 500 cells per cross-section, 50,000 cells. Cell counts are the analytic O-grid totals (`n_side² n_axial + 4 n_side n_radial n_axial`). Docker `blockMesh` was not available when this project was committed.

## Function objects (OpenFOAM v2506)

`controlDict` uses `libs` and `surfaceFieldValue` with `regionType patch`. It does not use deprecated `functionObjectLibs` or `surfaceRegion`.

- `inletPhi` / `outletPhi`: patch sums of `phi`
- `axisAndRadii`: true-axis line from (0 0 0) to (10 0 0), plus radial lines at x = 7, 8, and 9 m
- `pPlane7` / `pPlane9`: area-averaged `p` on cutting planes at x = 7 m and x = 9 m
- `wallShear`: `wallShearStress` on `walls`

Compare with `compare_to_analytical(reference="developed_gradient")`. That option uses the x = 7 m and x = 9 m plane averages when `postProcessing` is present, otherwise cell-band averages, and reports Hagen–Poiseuille `dp/dx = 32 μ U_bulk / D²` (0.32 Pa/m at density 1). Axis Umax comes from the axis sample when that file exists.

## Archive

Archive a finished workspace run into the Case Study #1 project folder:

`archive_case_results(case_dir="pipe3d-r1-tight", project_name="laminar-pipe-flow-case2-3d", run_label="r1_tight", confirm=false)`

Then confirm with `confirm=true`. The destination is `cases/projects/laminar-pipe-flow-case2-3d/results/<YYYY-MM-DD>_r1_tight/`.
