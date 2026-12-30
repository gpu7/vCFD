# laminar-pipe-flow-case2-3d — r6_parabolic 2026-12-30

Compact results archived from workspace case `pipe3d-r6-parabolic-b`.

- Project: `laminar-pipe-flow-case2-3d`
- Run date: `2026-12-30`
- Run label: `r6_parabolic`
- Source case: `pipe3d-r6-parabolic-b`
- Archived at: `2026-12-30T20:48:09Z`

## Metrics

- vcfd.json: case `pipe3d-r6-parabolic-b`, project `laminar-pipe-flow-case2-3d-r6-parabolic`, solver `simpleFoam`
- validation_summary.json: compact comparison record
- validation summary: Hagen–Poiseuille developed-gradient comparison for 'pipe3d-r6-parabolic-b' at time 684: axis or window Umax 2.00281 m/s versus centerline 2 m/s (0.14%). Developed dp/dx -0.3238 Pa/m sampled, -0.32 Pa/m analytical (1.2% relative) from postProcessing at x = 7 m and 9 m. Axis Umax 2.00281 m/s (max Ux on the axis sample in x = 7–9 m at x = 9 m). Density 1 kg/m³. Inlet flux -0.787134, outlet flux 0.787134, relative mass-balance error 0.
- validating: `True`
- openfoam_mode: `docker`
- reference: `developed_gradient`
- geometry: `circular_pipe_3d`
- time: `684`
- n_points: `17280`
- axis/window Umax: sampled `2.0028149`, analytical `2.0`, rel error `0.0014074500000000878`, x window `7.0`–`9.0`
- dp/dx: sampled `-0.32382906300000003` Pa/m, analytical `-0.32` Pa/m, rel error `0.011965821875000067`, planes `[7.0, 9.0]`
- pressure drop: sampled `3.2382906300000003` Pa, analytical `3.2` Pa, rel error `0.011965821875000032`
- mass balance: inlet `-0.787134258`, outlet `0.787134258`, rel error `0.0`
- profile errors: max abs `0.014001661982619096`, mean abs `0.003581660318049777`, max rel `0.007000830991309548` (centerline_velocity)
- analytical inputs: D `1.0` m, R `0.5` m, L `10.0` m, nu `0.01`, rho `1.0`, U_bulk `1.0`, Re `100.0`

## Included artifacts

- `README.md`
- `log.checkMesh`
- `log.simpleFoam`
- `validation_summary.json`
- `vcfd.json`
- `postProcessing/inletPhi/0/surfaceFieldValue.dat`
- `postProcessing/minmaxdomain/0/fieldMinMax.dat`
- `postProcessing/outletPhi/0/surfaceFieldValue.dat`
- `postProcessing/pPlane7/0/surfaceFieldValue.dat`
- `postProcessing/pPlane9/0/surfaceFieldValue.dat`
- `postProcessing/wallShear/0/wallShearStress.dat`
- `analysis/continuity.csv`
- `analysis/mesh_convergence.json`
- `analysis/profile.csv`
- `analysis/profile.svg`
- `analysis/residuals.csv`
- `analysis/residuals.svg`
- `RESULTS.md`

## Skipped

- `100`: solved time directories are excluded
- `200`: solved time directories are excluded
- `300`: solved time directories are excluded
- `400`: solved time directories are excluded
- `500`: solved time directories are excluded
- `600`: solved time directories are excluded
- `684`: solved time directories are excluded
- `validation.json`: file exceeds the 2097152 byte per-file cap; compact validation_summary.json was archived instead (3719741 bytes)
- `postProcessing/axisAndRadii/100`: solved time directories are excluded
- `postProcessing/axisAndRadii/100/axis_p_U.xy`: inside an excluded directory
- `postProcessing/axisAndRadii/100/radial7_p_U.xy`: inside an excluded directory
- `postProcessing/axisAndRadii/100/radial8_p_U.xy`: inside an excluded directory
- `postProcessing/axisAndRadii/100/radial9_p_U.xy`: inside an excluded directory
- `postProcessing/axisAndRadii/200`: solved time directories are excluded
- `postProcessing/axisAndRadii/200/axis_p_U.xy`: inside an excluded directory
- `postProcessing/axisAndRadii/200/radial7_p_U.xy`: inside an excluded directory
- `postProcessing/axisAndRadii/200/radial8_p_U.xy`: inside an excluded directory
- `postProcessing/axisAndRadii/200/radial9_p_U.xy`: inside an excluded directory
- `postProcessing/axisAndRadii/300`: solved time directories are excluded
- `postProcessing/axisAndRadii/300/axis_p_U.xy`: inside an excluded directory
- `postProcessing/axisAndRadii/300/radial7_p_U.xy`: inside an excluded directory
- `postProcessing/axisAndRadii/300/radial8_p_U.xy`: inside an excluded directory
- `postProcessing/axisAndRadii/300/radial9_p_U.xy`: inside an excluded directory
- `postProcessing/axisAndRadii/400`: solved time directories are excluded
- `postProcessing/axisAndRadii/400/axis_p_U.xy`: inside an excluded directory
- `postProcessing/axisAndRadii/400/radial7_p_U.xy`: inside an excluded directory
- `postProcessing/axisAndRadii/400/radial8_p_U.xy`: inside an excluded directory
- `postProcessing/axisAndRadii/400/radial9_p_U.xy`: inside an excluded directory
- `postProcessing/axisAndRadii/500`: solved time directories are excluded
- `postProcessing/axisAndRadii/500/axis_p_U.xy`: inside an excluded directory
- `postProcessing/axisAndRadii/500/radial7_p_U.xy`: inside an excluded directory
- `postProcessing/axisAndRadii/500/radial8_p_U.xy`: inside an excluded directory
- `postProcessing/axisAndRadii/500/radial9_p_U.xy`: inside an excluded directory
- `postProcessing/axisAndRadii/600`: solved time directories are excluded
- `postProcessing/axisAndRadii/600/axis_p_U.xy`: inside an excluded directory
- `postProcessing/axisAndRadii/600/radial7_p_U.xy`: inside an excluded directory
- `postProcessing/axisAndRadii/600/radial8_p_U.xy`: inside an excluded directory
- `postProcessing/axisAndRadii/600/radial9_p_U.xy`: inside an excluded directory
- `postProcessing/axisAndRadii/684`: solved time directories are excluded
- `postProcessing/axisAndRadii/684/axis_p_U.xy`: inside an excluded directory
- `postProcessing/axisAndRadii/684/radial7_p_U.xy`: inside an excluded directory
- `postProcessing/axisAndRadii/684/radial8_p_U.xy`: inside an excluded directory
- `postProcessing/axisAndRadii/684/radial9_p_U.xy`: inside an excluded directory
- `0`: OpenFOAM case dictionaries and mesh data are not archived
- `constant`: OpenFOAM case dictionaries and mesh data are not archived
- `system`: OpenFOAM case dictionaries and mesh data are not archived
- `constant/polyMesh`: constant/polyMesh/ is excluded
