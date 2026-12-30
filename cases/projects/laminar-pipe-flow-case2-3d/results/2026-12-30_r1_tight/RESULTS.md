# laminar-pipe-flow-case2-3d — r1_tight 2026-12-30

Compact results archived from workspace case `pipe3d-r1-tight`.

- Project: `laminar-pipe-flow-case2-3d`
- Run date: `2026-12-30`
- Run label: `r1_tight`
- Source case: `pipe3d-r1-tight`
- Archived at: `2026-12-30T17:30:38Z`

## Metrics

- vcfd.json: case `pipe3d-r1-tight`, project `laminar-pipe-flow-case2-3d-r1-tight`, solver `simpleFoam`
- validation summary: Hagen–Poiseuille developed-gradient comparison for 'pipe3d-r1-tight' at time 258: axis or window Umax 1.98241 m/s versus centerline 2 m/s (0.88%). Developed dp/dx -0.3296 Pa/m sampled, -0.32 Pa/m analytical (3.01% relative) from postProcessing at x = 7 m and 9 m. Axis Umax 1.98241 m/s (max Ux on the axis sample in x = 7–9 m at x = 9 m). Density 1 kg/m³. Inlet flux -0.782172, outlet flux 0.782172, relative mass-balance error 0.
- validating: `True`
- openfoam_mode: `docker`
- u_max_rel_error: `0.00879629999999998`
- delta_p_rel_error: `0.030055862499999975`
- delta_p_sampled_pa: `3.29617876`
- delta_p_analytical_pa: `3.2`

## Included artifacts

- `README.md`
- `log.checkMesh`
- `log.simpleFoam`
- `vcfd.json`
- `postProcessing/inletPhi/0/surfaceFieldValue.dat`
- `postProcessing/minmaxdomain/0/fieldMinMax.dat`
- `postProcessing/outletPhi/0/surfaceFieldValue.dat`
- `postProcessing/pPlane7/0/surfaceFieldValue.dat`
- `postProcessing/pPlane9/0/surfaceFieldValue.dat`
- `postProcessing/wallShear/0/wallShearStress.dat`
- `RESULTS.md`

## Skipped

- `100`: solved time directories are excluded
- `200`: solved time directories are excluded
- `258`: solved time directories are excluded
- `validation.json`: file exceeds the 2097152 byte per-file cap (2124513 bytes)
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
- `postProcessing/axisAndRadii/258`: solved time directories are excluded
- `postProcessing/axisAndRadii/258/axis_p_U.xy`: inside an excluded directory
- `postProcessing/axisAndRadii/258/radial7_p_U.xy`: inside an excluded directory
- `postProcessing/axisAndRadii/258/radial8_p_U.xy`: inside an excluded directory
- `postProcessing/axisAndRadii/258/radial9_p_U.xy`: inside an excluded directory
- `0`: OpenFOAM case dictionaries and mesh data are not archived
- `constant`: OpenFOAM case dictionaries and mesh data are not archived
- `system`: OpenFOAM case dictionaries and mesh data are not archived
- `constant/polyMesh`: constant/polyMesh/ is excluded
