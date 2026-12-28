# inhaler-passage-3d-pimple — gpu_pimple_0p4s 2026-12-28

Compact results archived from workspace case `inhaler_pimple`.

- Project: `inhaler-passage-3d-pimple`
- Run date: `2026-12-28`
- Run label: `gpu_pimple_0p4s`
- Source case: `inhaler_pimple`
- Archived at: `2026-12-28T19:04:29Z`

## Metrics

- vcfd.json: case `inhaler_pimple`, project `inhaler-passage-3d-pimple`, solver `pimpleFoam`

## Included artifacts

- `README.md`
- `log.checkMesh`
- `vcfd.json`
- `postProcessing/inletLeftP/0/surfaceFieldValue.dat`
- `postProcessing/inletRightP/0/surfaceFieldValue.dat`
- `postProcessing/outletP/0/surfaceFieldValue.dat`
- `RESULTS.md`

## Skipped

- `0.02`: solved time directories are excluded
- `0.04`: solved time directories are excluded
- `0.06`: solved time directories are excluded
- `0.08`: solved time directories are excluded
- `0.1`: solved time directories are excluded
- `0.12`: solved time directories are excluded
- `0.14`: solved time directories are excluded
- `0.16`: solved time directories are excluded
- `0.18`: solved time directories are excluded
- `0.2`: solved time directories are excluded
- `0.22`: solved time directories are excluded
- `0.24`: solved time directories are excluded
- `0.26`: solved time directories are excluded
- `0.28`: solved time directories are excluded
- `0.3`: solved time directories are excluded
- `0.32`: solved time directories are excluded
- `0.34`: solved time directories are excluded
- `0.36`: solved time directories are excluded
- `0.38`: solved time directories are excluded
- `0.4`: solved time directories are excluded
- `0`: OpenFOAM case dictionaries and mesh data are not archived
- `cad`: OpenFOAM case dictionaries and mesh data are not archived
- `constant`: OpenFOAM case dictionaries and mesh data are not archived
- `system`: OpenFOAM case dictionaries and mesh data are not archived
- `constant/polyMesh`: constant/polyMesh/ is excluded

## Transient pimpleFoam vs steady simpleFoam

- Solver and hardware: laminar transient `pimpleFoam` on AWS EC2 `openfoam-gpu` (`g4dn.xlarge`, Tesla T4, `petscFoam` CUDA), `endTime = 0.4` s, adaptive time-stepping (`maxCo = 1.0`, `deltaT ~ 4.17e-5` s), about 2 hr 7 min total wall time (20 time directories `0.02`–`0.4` s).
- Transient inlet pressure (`p/rho`, `outlet = 0`) over `0.10–0.40` s oscillates between `6.17` and `7.05` m²/s² (mean `6.57` m²/s², corresponding to `~8.05 Pa` at `rho = 1.225 kg/m³`, range `7.56–8.63 Pa`), with mild left-right inlet asymmetry emerging by `0.36–0.40` s (`6.342` vs `6.362` m²/s²).
- Comparison to steady `simpleFoam` (`inhaler-passage-3d`): steady `simpleFoam` plateaued and oscillated around `7.76 Pa` mean (`7.30–8.26 Pa` over iterations 1500–2000). The `pimpleFoam` run confirms the swirling chamber flow is physically unsteady and produces a consistent mean pressure drop.
- `log.pimpleFoam` was not captured locally because the Mac 1-hour `JobManager` timeout terminated the local SSH wrapper while the remote Docker container finished cleanly on `openfoam-gpu` and results were synced back via `rsync`.
