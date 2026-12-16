# laminar-pipe-flow-case2

Wolf Dynamics laminar-channel tutorial, case 2. The OpenFOAM dictionaries in this folder are the tutorial files, copied verbatim. A voice-driven run on 16 December 2026 is recorded under `results/2026-12-16_voice_run/`.

## Source

Tutorial `T2_hagen_poiseuille.pdf` (Wolf Dynamics, joegi, 2017), path `$PTOFC/101OF/laminar_pipe/case2`. Imported from the owner's `laminar_pipe/case2`. The parent `README.CASES` line for this case is "Velocity BC + simpleFoam". Dictionary headers say OpenFOAM 4.x. Archive sha256 `3d03d49560353ca2f84656c2c8d8e8abdda7f5fdc952984608324152c13e0c29`.

## Geometry

Same 2D planar channel as case 0. One `blockMesh` block, `simpleGrading (1 1 1)`. `system/blockMeshDict` matches case 0 byte for byte.

| Item | Value |
| --- | --- |
| x | 0 to 10 m |
| y | −0.5 to 0.5 m |
| z | 0 to 0.1 m |
| Height H | 1.0 m (half-height 0.5 m) |
| Cells | 100 × 10 × 1 |
| Walls | top, bottom |
| Patches | inlet, outlet |
| Empty | front, back |

The PDF text says "diameter 0.5 m". The mesh spans y = −0.5 to 0.5, and Re = 100 uses H = 1.0 m, so 0.5 m is the half-height.

## Fluid and Reynolds number

`constant/transportProperties` sets `transportModel Newtonian` and `nu = 0.01` m²/s. `constant/turbulenceProperties` sets `simulationType laminar`. The `RAS` sub-dictionary still names `kOmegaSST` with `turbulence on`; that block is not the selected model.

Inlet velocity is `(1 0 0)` m/s. With H = 1.0 m, Re_H = U_in H / nu = 100. `0/U` and `0/p` match case 0 byte for byte.

## Solver

`system/controlDict` sets `application simpleFoam`, `endTime 1000`, `deltaT 1`, `writeControl runTime`, `writeInterval 10`, `writePrecision 8`.

`fvSchemes` uses `steadyState` time, `div(phi,U) bounded Gauss linear`, and `div((nuEff*dev2(T(grad(U))))) Gauss linear`.

`fvSolution` uses SIMPLE with `nNonOrthogonalCorrectors 1`, `pRefCell 0`, `pRefValue 0`, and `residualControl` of `1e-4` on `p`, `U`, `nuTilda`, `k`, and `omega`. Relaxation is `p 0.3` and `U 0.7` (`k` and `omega` are also `0.7`). A commented SIMPLEC block relaxes `U` at `0.9` and is inactive.

`controlDict` enables the same `fieldMinMax` and inlet/outlet patch sums as case 0. Those writes go to `postProcessing/`, which is not in Git. `decomposeParDict` asks for 4 Scotch subdomains. `README.FIRST` runs `simpleFoam` in serial.

## Boundary conditions

Pressure is kinematic (`dimensions [0 2 -2 0 0 0 0]`).

| Patch | U | p |
| --- | --- | --- |
| inlet | `fixedValue (1 0 0)` | `zeroGradient` |
| outlet | `zeroGradient` | `fixedValue 0` (`value $internalField`; internal field is `uniform 0`) |
| top, bottom | `fixedValue (0 0 0)` (no-slip) | `zeroGradient` |
| front, back | `empty` | `empty` |

## Analytic model

Fully developed planar Poiseuille. Incompressible volume flux fixes U_mean = U_in = 1 m/s, and the centerline speed is u_max = 1.5 U_mean = 1.5 m/s:

u(y) = 1.5 (1 − (y / 0.5)²)

`gnuplot/gnuplot_script` reads `postProcessing/sampleDict/108/s2_U.xy`, overlays coefficient `1.468`, and the title still says "Solution at time 20 s". `README.FIRST` says to point that script at the sampled time. `gnuplot/GNUPLOT.README` still cites time 20 and the same `1.468` coefficient. The notebook intro still says `icoFoam`, one cell uses `vmax = 1.4`, and a later cell takes `max` of the sampled velocity and labels the series `icoFoam`. Those peaks are plot settings. The planar result for this inlet velocity is 1.5 m/s.

`sampleDict` uses `interpolationScheme cell`. Line `s1` is the centerline; line `s2` is the vertical sample at x = 9 from y = −1 to y = 1.

## modifyMesh

`system/modifyMeshDict` matches case 0. The active move sends (8 0 0) to (8.098 0.085 0) and (8 0 0.1) to (8.098 0.085 0.1). The utility changes the mesh only when `modifyMesh` is run. `README.FIRST` note 1 says to run `modifyMesh` for a poor-quality mesh and then compare solutions. The listed run steps are `blockMesh`, `checkMesh`, and `simpleFoam`.

## Files kept

`0/U`, `0/p`, `system/` (`blockMeshDict`, `controlDict`, `fvSchemes`, `fvSolution`, `sampleDict`, `decomposeParDict`, `modifyMeshDict`), `constant/transportProperties`, `constant/turbulenceProperties`, and an empty `constant/polyMesh/` held by `.gitkeep`. Also `README.FIRST`, `gnuplot/`, and `python/laminar_pipe.ipynb`. No mesh, solved time directories, logs, or `postProcessing/`.

## vCFD pipe template

`cases/templates/hagen_poiseuille` is a different case: axisymmetric wedge, radius 0.05 m, length 2.0 m, 50 axial × 20 radial, `simpleFoam`. This project is the Wolf Dynamics planar channel. Both use `simpleFoam`. The geometry, mesh, viscosity, and inlet speed differ.

## Results

Voice run on 16 December 2026. Full write-up: [`results/2026-12-16_voice_run/RESULTS.md`](results/2026-12-16_voice_run/RESULTS.md).

The solve ran in `cases/workspace/channel2`. The dictionaries were byte-identical to this project. OpenFOAM 2506 ran in Docker.

simpleFoam converged in 108 SIMPLE iterations (residuals Ux 3.51e-05, Uy 9.96e-05, p 1.15e-05). Outlet max Ux was 1.4679 vs 1.5 analytical (−2.14%; −1.15% vs the parabola at the nearest cell centre y = ±0.05). Profile max absolute error was 1.14% of u_max, L2 1.00%. Raw inlet-outlet dp was 1.5329 vs 1.2 (+27.7%, inflated by entry-region development loss). Developed-region (x ≥ 5) gradient was −0.11895 vs −0.12 (−0.87%).

Follow-up: the four tutorial `surfaceRegion` function objects are unknown in OpenFOAM v2506. The solver logged warnings and wrote no output from them. Those objects are unchanged in this record.

## Status

Validated by voice run 2026-12-16. See Results. Follow-up work is a project-based `create_case` and a planar analytic comparison. Current MCP tools target the axisymmetric pipe template.
