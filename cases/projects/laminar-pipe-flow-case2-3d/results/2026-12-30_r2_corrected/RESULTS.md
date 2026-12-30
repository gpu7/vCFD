# laminar-pipe-flow-case2-3d — r2_corrected 2026-12-30

Compact results archived from workspace case `pipe3d-r2-corrected`.

- Project: `laminar-pipe-flow-case2-3d`
- Run date: `2026-12-30`
- Run label: `r2_corrected`
- Source case: `pipe3d-r2-corrected`
- Archived at: `2026-12-30T17:58:27Z`

## Metrics

- vcfd.json: case `pipe3d-r2-corrected`, project `laminar-pipe-flow-case2-3d-r2-corrected`, solver `simpleFoam`
- validation_summary.json: compact comparison record
- validation summary: Hagen–Poiseuille developed-gradient comparison for 'pipe3d-r2-corrected' at time 266: axis or window Umax 1.98663 m/s versus centerline 2 m/s (0.67%). Developed dp/dx -0.3241 Pa/m sampled, -0.32 Pa/m analytical (1.28% relative) from postProcessing at x = 7 m and 9 m. Axis Umax 1.98663 m/s (max Ux on the axis sample in x = 7–9 m at x = 9 m). Density 1 kg/m³. Inlet flux -0.782172, outlet flux 0.782172, relative mass-balance error 0.
- validating: `True`
- openfoam_mode: `docker`
- reference: `developed_gradient`
- geometry: `circular_pipe_3d`
- time: `266`
- n_points: `10000`
- axis/window Umax: sampled `1.986632`, analytical `2.0`, rel error `0.006684000000000023`, x window `7.0`–`9.0`
- dp/dx: sampled `-0.324080711` Pa/m, analytical `-0.32` Pa/m, rel error `0.012752221875000046`, planes `[7.0, 9.0]`
- pressure drop: sampled `3.2408071100000004` Pa, analytical `3.2` Pa, rel error `0.01275222187500008`
- mass balance: inlet `-0.782172325`, outlet `0.782172325`, rel error `0.0`
- profile errors: max abs `0.021564868291650496`, mean abs `0.007585977588319573`, max rel `0.010782434145825248` (centerline_velocity)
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
- `266`: solved time directories are excluded
- `validation.json`: file exceeds the 2097152 byte per-file cap; compact validation_summary.json was archived instead (2130479 bytes)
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
- `postProcessing/axisAndRadii/266`: solved time directories are excluded
- `postProcessing/axisAndRadii/266/axis_p_U.xy`: inside an excluded directory
- `postProcessing/axisAndRadii/266/radial7_p_U.xy`: inside an excluded directory
- `postProcessing/axisAndRadii/266/radial8_p_U.xy`: inside an excluded directory
- `postProcessing/axisAndRadii/266/radial9_p_U.xy`: inside an excluded directory
- `0`: OpenFOAM case dictionaries and mesh data are not archived
- `constant`: OpenFOAM case dictionaries and mesh data are not archived
- `system`: OpenFOAM case dictionaries and mesh data are not archived
- `constant/polyMesh`: constant/polyMesh/ is excluded
