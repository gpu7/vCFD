# laminar-pipe-flow-case0

Wolf Dynamics laminar-channel tutorial, case 0. The OpenFOAM dictionaries in this folder are the tutorial files, copied verbatim. vCFD has not run this case.

## Source

Tutorial `T2_hagen_poiseuille.pdf` (Wolf Dynamics, joegi, 2017), path `$PTOFC/101OF/laminar_pipe/case0`. Imported from the owner's `laminar_pipe/case0`. The parent `README.CASES` line for this case is "Velocity BC + modifyMesh to get bad quality cells + writePrecision". Dictionary headers say OpenFOAM 4.x. Archive sha256 `3d03d49560353ca2f84656c2c8d8e8abdda7f5fdc952984608324152c13e0c29`.

## Geometry

This is a 2D planar channel. One `blockMesh` block, `simpleGrading (1 1 1)`.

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

`constant/transportProperties` sets `nu = 0.01` m²/s. Commented alternatives `0.05` and `0.000004` are inactive. Inlet velocity is `(1 0 0)` m/s. With H = 1.0 m, Re_H = U_in H / nu = 100.

## Solver

`system/controlDict` sets `application icoFoam`, `endTime 20`, `deltaT 0.05`, `writeControl runTime`, `writeInterval 1`, `writePrecision 8`.

`fvSchemes` uses Euler time and `div(phi,U) Gauss linear`. `fvSolution` uses PISO with `nCorrectors 1` and `nNonOrthogonalCorrectors 0`. `pRefCell` and `pRefValue` are commented out.

`controlDict` also enables `fieldMinMax` on `p` and `U`, plus inlet and outlet patch sums. Those writes go to `postProcessing/`, which is not in Git. `decomposeParDict` asks for 4 Scotch subdomains. `README.FIRST` runs `icoFoam` in serial.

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

The notebook and gnuplot scripts call the same shape Hagen–Poiseuille and draw it with `rmax = 0.5` and a sample peak (`vmax = 1.4` in the notebook, coefficient `1.468` in `gnuplot/gnuplot_script` and `gnuplot/GNUPLOT.README`). Those peaks are plot settings. The planar result for this inlet velocity is 1.5 m/s.

`sampleDict` line `s2` is a vertical sample at x = 9, from y = −1 to y = 1 (the channel itself is only y = −0.5 to 0.5). Line `s1` is the centerline from (0 0 0) to (10 0 0).

## modifyMesh

`system/modifyMeshDict` is present. The active move sends (8 0 0) to (8.098 0.085 0) and (8 0 0.1) to (8.098 0.085 0.1). The utility changes the mesh only when `modifyMesh` is run. `README.FIRST` runs `blockMesh` and `icoFoam` and does not call `modifyMesh`. The post-move sample (centerline shifted to y = 0.1) is commented out in `sampleDict`.

## Files kept

`0/U`, `0/p`, `system/` (`blockMeshDict`, `controlDict`, `fvSchemes`, `fvSolution`, `sampleDict`, `decomposeParDict`, `modifyMeshDict`), `constant/transportProperties`, and an empty `constant/polyMesh/` held by `.gitkeep`. Also the small tutorial helpers `README.FIRST`, `gnuplot/`, and `python/laminar_pipe.ipynb`. No mesh, solved time directories, logs, or `postProcessing/`.

## vCFD pipe template

`cases/templates/hagen_poiseuille` is a different case: axisymmetric wedge, radius 0.05 m, length 2.0 m, 50 axial × 20 radial, `simpleFoam`. This project is the Wolf Dynamics planar channel.

## Status

Inputs imported. This case has not been run in vCFD. Follow-up work is a project-based `create_case`, an `icoFoam` run, and a planar analytic comparison. Current MCP tools target the axisymmetric pipe template.
