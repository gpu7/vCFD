# laminar-pipe-flow-case2-3d — r4_medium 2026-12-30

Compact results archived from workspace case `pipe3d-r4-medium`.

- Project: `laminar-pipe-flow-case2-3d`
- Run date: `2026-12-30`
- Run label: `r4_medium`
- Source case: `pipe3d-r4-medium`
- Archived at: `2026-12-30T19:41:36Z`

## Metrics

- vcfd.json: case `pipe3d-r4-medium`, project `laminar-pipe-flow-case2-3d-r4-medium`, solver `simpleFoam`
- validation_summary.json: compact comparison record
- validation summary: Hagen–Poiseuille developed-gradient comparison for 'pipe3d-r4-medium' at time 336: axis or window Umax 1.99019 m/s versus centerline 2 m/s (0.49%). Developed dp/dx -0.3236 Pa/m sampled, -0.32 Pa/m analytical (1.14% relative) from postProcessing at x = 7 m and 9 m. Axis Umax 1.99019 m/s (max Ux on the axis sample in x = 7–9 m at x = 9 m). Density 1 kg/m³. Inlet flux -0.783157, outlet flux 0.783157, relative mass-balance error 0.
- validating: `True`
- openfoam_mode: `docker`
- reference: `developed_gradient`
- geometry: `circular_pipe_3d`
- time: `336`
- n_points: `17280`
- axis/window Umax: sampled `1.9901879`, analytical `2.0`, rel error `0.004906049999999995`, x window `7.0`–`9.0`
- dp/dx: sampled `-0.3236384825` Pa/m, analytical `-0.32` Pa/m, rel error `0.011370257812499951`, planes `[7.0, 9.0]`
- pressure drop: sampled `3.236384825` Pa, analytical `3.2` Pa, rel error `0.011370257812499951`
- mass balance: inlet `-0.783157153`, outlet `0.783157153`, rel error `0.0`
- profile errors: max abs `0.01866976198261905`, mean abs `0.005184615233861517`, max rel `0.009334880991309524` (centerline_velocity)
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
- `analysis/residuals.csv`
- `analysis/residuals.svg`
- `RESULTS.md`

## Skipped

- `100`: solved time directories are excluded
- `200`: solved time directories are excluded
- `300`: solved time directories are excluded
- `336`: solved time directories are excluded
- `validation.json`: file exceeds the 2097152 byte per-file cap; compact validation_summary.json was archived instead (3710603 bytes)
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
- `postProcessing/axisAndRadii/336`: solved time directories are excluded
- `postProcessing/axisAndRadii/336/axis_p_U.xy`: inside an excluded directory
- `postProcessing/axisAndRadii/336/radial7_p_U.xy`: inside an excluded directory
- `postProcessing/axisAndRadii/336/radial8_p_U.xy`: inside an excluded directory
- `postProcessing/axisAndRadii/336/radial9_p_U.xy`: inside an excluded directory
- `0`: OpenFOAM case dictionaries and mesh data are not archived
- `constant`: OpenFOAM case dictionaries and mesh data are not archived
- `system`: OpenFOAM case dictionaries and mesh data are not archived
- `constant/polyMesh`: constant/polyMesh/ is excluded
