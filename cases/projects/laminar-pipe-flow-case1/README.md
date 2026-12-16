# laminar-pipe-flow-case1

Wolf Dynamics laminar-channel tutorial, case 1. The OpenFOAM dictionaries in this folder are the tutorial files, copied verbatim. vCFD has not run this case.

## Source

Tutorial `T2_hagen_poiseuille.pdf` (Wolf Dynamics, joegi, 2017), path `$PTOFC/101OF/laminar_pipe/case1`. Imported from the owner's `laminar_pipe/case1`. The parent `README.CASES` line for this case is "Pressure BC". Dictionary headers say OpenFOAM 4.x. Archive sha256 `3d03d49560353ca2f84656c2c8d8e8abdda7f5fdc952984608324152c13e0c29`.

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

The PDF text says "diameter 0.5 m". The mesh spans y = −0.5 to 0.5, and the design Re = 100 uses H = 1.0 m, so 0.5 m is the half-height.

## Fluid

`constant/transportProperties` sets `nu = 0.01` m²/s. Commented alternatives `0.05` and `0.000004` are inactive. There is no `turbulenceProperties` dictionary. `icoFoam` treats the viscosity as laminar.

## Solver

`system/controlDict` sets `application icoFoam`, `endTime 20`, `deltaT 0.05`, `writeControl runTime`, `writeInterval 1`, `writePrecision 8`. A commented alternative sets `writeControl timeStep` and `writeInterval 100`.

`fvSchemes` uses Euler time and `div(phi,U) Gauss linear`. `fvSolution` uses PISO with `nCorrectors 1`, `nNonOrthogonalCorrectors 0`, `pRefCell 0`, and `pRefValue 0`.

`controlDict` enables the same `fieldMinMax` and inlet/outlet patch sums as case 0. Those writes go to `postProcessing/`, which is not in Git. `decomposeParDict` asks for 4 Scotch subdomains. `README.FIRST` runs `icoFoam` in serial.

This case has no `modifyMeshDict`.

## Boundary conditions

Pressure is kinematic (`dimensions [0 2 -2 0 0 0 0]`). The flow is pressure-driven.

| Patch | U | p |
| --- | --- | --- |
| inlet | `pressureNormalInletOutletVelocity`, `value (0 0 0)` | `fixedValue 1.53103` |
| outlet | `zeroGradient` | `fixedValue 0` |
| top, bottom | `fixedValue (0 0 0)` (no-slip) | `zeroGradient` |
| front, back | `empty` | `empty` |

A `totalPressure` inlet is commented out in `0/p`, with `p0 uniform 2.025`. The active inlet pressure is the `fixedValue`.

## Analytic model

Planar Poiseuille, u_max = 1.5 U_mean. Inlet speed is not fixed, so the mean speed comes from the pressure drop:

U_mean = H² (p_in − p_out) / (12 nu L) = 1.53103 / (12 × 0.01 × 10) = 1.275858333 m/s

u_max = 1.9137875 m/s

Re_H = U_mean H / nu = 127.5858333

The design point shared with the velocity-driven cases is U = 1 m/s and Re_H = 100. That mean speed needs Δp = 12 nu U L / H² = 1.2. The dictionary value is 1.53103.

`gnuplot/gnuplot_script` overlays `1.6230534 * (1 - (y/0.5)^2)`. The notebook sets the parabola peak to `max` of the sampled axial velocity and labels the series `icoFoam`. Those plot peaks are samples. The planar centerline for this pressure drop is 1.9137875 m/s.

`sampleDict` uses `midPointAndFace` on the centerline `(0 0 0)`–`(10 0 0)` and on the vertical line at x = 9 from y = −1 to y = 1.

## Files kept

`0/U`, `0/p`, `system/` (`blockMeshDict`, `controlDict`, `fvSchemes`, `fvSolution`, `sampleDict`, `decomposeParDict`), `constant/transportProperties`, and an empty `constant/polyMesh/` held by `.gitkeep`. Also `README.FIRST`, `gnuplot/gnuplot_script`, and `python/laminar_pipe.ipynb`. Case 1 has no `GNUPLOT.README` and no `modifyMeshDict`. No mesh, solved time directories, logs, or `postProcessing/`.

## vCFD pipe template

`cases/templates/hagen_poiseuille` is a different case: axisymmetric wedge, radius 0.05 m, length 2.0 m, 50 axial × 20 radial, `simpleFoam`. This project is the Wolf Dynamics planar channel, pressure-driven, `icoFoam`.

## Status

Inputs imported. This case has not been run in vCFD. Follow-up work is a project-based `create_case`, an `icoFoam` run, and a planar analytic comparison. Current MCP tools target the axisymmetric pipe template.
