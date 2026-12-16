# laminar-pipe-flow-case1

Wolf Dynamics laminar-channel tutorial, case 1. The OpenFOAM dictionaries in this folder are the tutorial files, copied verbatim. A voice-driven run on 16 December 2026 is recorded under `results/2026-12-16_voice_run/`.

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

## Results

Voice run on 16 December 2026. Full write-up: [`results/2026-12-16_voice_run/RESULTS.md`](results/2026-12-16_voice_run/RESULTS.md).

The solve finished in `cases/workspace/channel1` (return code 0, OpenFOAM 2506 in Docker, `icoFoam`) and reached endTime 20. It had **not** reached steady state. Outlet mean Ux was 0.9995 at t = 15, 1.0739 at t = 18, 1.0943 at t = 19, and 1.1128 at t = 20, still rising by about 0.0185 m/s per second. Final initial residuals were about 1e-3 (Ux 1.03e-3, Uy 1.83e-3). Max |U(19) − U(20)| was 0.0293. At t = 20 the outlet mean is 1.1128 m/s (Re_H 111.3), not the steady mean implied by the imposed drop. A rough extrapolation gives a steady mean of about 1.30 m/s. That figure is an estimate, not a measurement. This run is not validated. Follow-up is a rerun with a longer endTime.

Settings were sha256-identical to this project at collection. The voice run's `compare_to_analytical` JSON is saved as `results/2026-12-16_voice_run/validation.json`. Verbatim summary:

> Planar Poiseuille comparison for 'channel1' at time 20: mean velocity 1.27586 m/s, centerline 1.91379 m/s. Numerical max velocity 1.62305 m/s (15.19% from centerline). Pressure drop 1.522 Pa sampled, 1.531 Pa analytical (0.572% relative). Sampled x from 8 to 9 m. Density 1 kg/m³. Mean velocity comes from the imposed pressure drop.

`validating` is true, `pressure_driven` is true, and Re is 127.5858. The tool's mean and centerline come from the imposed drop, H²·Δp/(12·ν·L). That reference assumes steady fully developed flow. The tool does not check steadiness, so the 15.19% velocity gap is the unsteady state measured against that steady reference. A box re-run at `de5b189` matched all 113 leaf values except `validation_path`.

Supporting field comparison at t = 20: outlet max Ux 1.623072, which is −2.77% versus the parabola on the computed mean (peak 1.66926), max absolute error 1.77% of that peak. max/mean is 1.4585 versus 1.4706 for the exact discrete solution on this 10-cell mesh. Developed gradient for x ≥ 5 is −0.15226 versus the imposed −0.153103 (−0.55%). Case 0, which was steady, had outlet max 1.4702, mean 1.0000, and developed gradient −0.11889.

Further follow-ups, unchanged in this record: `compare_to_analytical` could warn when the field is not steady; the four tutorial `surfaceRegion` function objects are unknown in OpenFOAM v2506; no mesh logs were found.

## Status

Run completed 2026-12-16; not steady at t=20, not validated. See Results. Follow-up is a rerun with a longer endTime. Current MCP tools target the axisymmetric pipe template.
