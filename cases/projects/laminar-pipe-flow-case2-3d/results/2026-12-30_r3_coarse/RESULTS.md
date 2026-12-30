# laminar-pipe-flow-case2-3d — r3_coarse 2026-12-30

Compact results archived from workspace case `pipe3d-r3-coarse`.

- Project: `laminar-pipe-flow-case2-3d`
- Run date: `2026-12-30`
- Run label: `r3_coarse`
- Source case: `pipe3d-r3-coarse`
- Archived at: `2026-12-30T18:16:46Z`

## Metrics

- vcfd.json: case `pipe3d-r3-coarse`, project `laminar-pipe-flow-case2-3d-r3-coarse`, solver `simpleFoam`
- validation_summary.json: compact comparison record
- validation summary: Hagen–Poiseuille developed-gradient comparison for 'pipe3d-r3-coarse' at time 202: axis or window Umax 1.98 m/s versus centerline 2 m/s (1.00%). Developed dp/dx -0.3248 Pa/m sampled, -0.32 Pa/m analytical (1.5% relative) from postProcessing at x = 7 m and 9 m. Axis Umax 1.98 m/s (max Ux on the axis sample in x = 7–9 m at x = 9 m). Density 1 kg/m³. Inlet flux -0.780361, outlet flux 0.780361, relative mass-balance error 0.
- validating: `True`
- openfoam_mode: `docker`
- reference: `developed_gradient`
- geometry: `circular_pipe_3d`
- time: `202`
- n_points: `5120`
- axis/window Umax: sampled `1.9800047`, analytical `2.0`, rel error `0.009997649999999969`, x window `7.0`–`9.0`
- dp/dx: sampled `-0.3247851865` Pa/m, analytical `-0.32` Pa/m, rel error `0.014953707812499946`, planes `[7.0, 9.0]`
- pressure drop: sampled `3.247851865` Pa, analytical `3.2` Pa, rel error `0.014953707812499911`
- mass balance: inlet `-0.780361288`, outlet `0.780361288`, rel error `0.0`
- profile errors: max abs `0.02650006400280258`, mean abs `0.012114112510769685`, max rel `0.01325003200140129` (centerline_velocity)
- analytical inputs: D `1.0` m, R `0.5` m, L `10.0` m, nu `0.01`, rho `1.0`, U_bulk `1.0`, Re `100.0`

## Included artifacts

- `README.md`
- `log.checkMesh`
- `log.simpleFoam`
- `validation.json`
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
- `202`: solved time directories are excluded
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
- `postProcessing/axisAndRadii/202`: solved time directories are excluded
- `postProcessing/axisAndRadii/202/axis_p_U.xy`: inside an excluded directory
- `postProcessing/axisAndRadii/202/radial7_p_U.xy`: inside an excluded directory
- `postProcessing/axisAndRadii/202/radial8_p_U.xy`: inside an excluded directory
- `postProcessing/axisAndRadii/202/radial9_p_U.xy`: inside an excluded directory
- `0`: OpenFOAM case dictionaries and mesh data are not archived
- `constant`: OpenFOAM case dictionaries and mesh data are not archived
- `system`: OpenFOAM case dictionaries and mesh data are not archived
- `constant/polyMesh`: constant/polyMesh/ is excluded
