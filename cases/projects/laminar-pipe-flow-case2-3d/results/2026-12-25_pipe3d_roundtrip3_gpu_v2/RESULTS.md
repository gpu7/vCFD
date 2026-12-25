# laminar-pipe-flow-case2-3d — pipe3d_roundtrip3_gpu_v2 2026-12-25

Compact results archived from workspace case `pipe3d_roundtrip3`.

- Project: `laminar-pipe-flow-case2-3d`
- Run date: `2026-12-25`
- Run label: `pipe3d_roundtrip3_gpu_v2`
- Source case: `pipe3d_roundtrip3`
- Archived at: `2026-12-25T16:09:09Z`

## Metrics

- vcfd.json: case `pipe3d_roundtrip3`, project `laminar-pipe-flow-case2-3d`, solver `simpleFoam`
- validation summary: Hagen–Poiseuille comparison for 'pipe3d_roundtrip3' at time 126: mean velocity 1 m/s, centerline 2 m/s (2 x mean). Numerical max velocity 1.97272 m/s (1.36% from centerline). Pressure drop 3.296 Pa sampled, 3.2 Pa analytical (2.99% relative). Sampled x from 8 to 9 m. Density 1 kg/m³.
- validating: `True`
- openfoam_mode: `docker`
- u_max_rel_error: `0.013641099999999962`
- delta_p_rel_error: `0.029875309510638687`
- delta_p_sampled_pa: `3.295600990434044`
- delta_p_analytical_pa: `3.2`

## Included artifacts

- `README.md`
- `log.simpleFoam`
- `validation.json`
- `vcfd.json`
- `RESULTS.md`

## Skipped

- `10`: solved time directories are excluded
- `100`: solved time directories are excluded
- `110`: solved time directories are excluded
- `120`: solved time directories are excluded
- `126`: solved time directories are excluded
- `20`: solved time directories are excluded
- `30`: solved time directories are excluded
- `40`: solved time directories are excluded
- `50`: solved time directories are excluded
- `60`: solved time directories are excluded
- `70`: solved time directories are excluded
- `80`: solved time directories are excluded
- `90`: solved time directories are excluded
- `postProcessing/minmaxdomain/0/fieldMinMax.dat`: not on the compact allow-list (48648 bytes)
- `figures/view_U_slice.py`: not on the compact allow-list (5576 bytes)
- `0`: OpenFOAM case dictionaries and mesh data are not archived
- `constant`: OpenFOAM case dictionaries and mesh data are not archived
- `system`: OpenFOAM case dictionaries and mesh data are not archived
- `constant/polyMesh`: constant/polyMesh/ is excluded
