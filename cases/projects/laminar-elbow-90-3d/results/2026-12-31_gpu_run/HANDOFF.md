# Client handoff — laminar-elbow-90-3d

Run `gpu_run` on `2026-12-31` from case `elbow90`.

## Run and case overview

- Project: `laminar-elbow-90-3d`
- Source case: `elbow90`
- Run label: `gpu_run`
- Run date: `2026-12-31`
- Solver: `simpleFoam`
- OpenFOAM version: `v2506`

## Mesh and convergence summary

- checkMesh: passed
- cells: `732602`
- max non-orthogonality: `44.280329`
- mesh source: `analysis/mesh_convergence.json`
- iterations: `964`
- solver converged: `True`
- final residuals: Ux=2.6997777e-09, Uy=5.576722e-09, Uz=9.7946613e-09, p=4.8397519e-09
- residuals meet residualControl: `True`
- last continuity: local `1.0100056e-07`, global `1.7260205e-11`, cumulative `-3.1204827e-08`
- mass balance relative imbalance: `0.0` (inlet `-0.0208468479`, outlet `0.0208468479`)

## Quantitative results

- validation summary: Elbow run elbow90 at iteration 964: inlet-to-outlet kinematic pressure drop 9725.30617. Overall K = 13.8039 using U_in = 37.53753754 m/s and density 1. Subtracting Hagen-Poiseuille fL/D = 11.0378 over centerline length 0.45945 m leaves K_bend_and_entrance = 2.7661. Re = 100, Dean number = 59.1275. Inlet flux -0.0208468479, outlet flux 0.0208468479, relative mass-balance error 0.0.
- validating: `False`
- delta_p_sampled_pa: `9725.30617`

## Included deliverables

- Report PDF: `REPORT.pdf`
- CSV files:
  - `analysis/continuity.csv`
  - `analysis/residuals.csv`
- ParaView PNGs:
  - `renders/mesh_overview.png`
  - `renders/pressure_slice.png`
  - `renders/velocity_slice.png`
- Mesh and convergence proof:
  - `RESULTS.md`
  - `analysis/mesh_convergence.json`
  - `log.checkMesh`
- Mass-flux .dat files:
  - `postProcessing/inletP/0/surfaceFieldValue.dat`
  - `postProcessing/inletPhi/0/surfaceFieldValue.dat`
  - `postProcessing/minmaxdomain/0/fieldMinMax.dat`
  - `postProcessing/outletP/0/surfaceFieldValue.dat`
  - `postProcessing/outletPhi/0/surfaceFieldValue.dat`
  - `postProcessing/wallShear/0/wallShearStress.dat`

## Reproducible case archive

Package a client OpenFOAM case and mesh archive with:

```bash
./scripts/package_client_case.sh cases/workspace/elbow90
```

Default format is `.tar.zst` when `zstd` is installed, otherwise `.tar.gz`.
The archive includes `0/` or `0.orig/`, `constant/`, `system/`, and optional
`analysis/` and `renders/`. Reusable vCFD automation and AI scripts stay
vCFD intellectual property and are not included in the client archive.

## RESULTS.md excerpt

# laminar-elbow-90-3d — gpu_run 2026-12-31

Compact results archived from workspace case `elbow90`.

- Project: `laminar-elbow-90-3d`
- Run date: `2026-12-31`
- Run label: `gpu_run`
- Source case: `elbow90`
- Archived at: `2026-12-31T21:20:14Z`

## Metrics

- vcfd.json: case `elbow90`, project `laminar-elbow-90-3d`, solver `simpleFoam`

## Included artifacts

- `README.md`
- `log.checkMesh`
- `log.simpleFoam`
- `vcfd.json`
- `validation_summary.json`
- `postProcessing/inletP/0/surfaceFieldValue.dat`
- `postProcessing/inletPhi/0/surfaceFieldValue.dat`
- `postProcessing/minmaxdomain/0/fieldMinMax.dat`

## Missing or incomplete inputs

- validation.json was not present; quantitative metrics came from validation_summary.json.

## Disclaimer

CFD simulation and modeling services — not licensed Professional Engineering (PE) design sign-off.

This handoff documents CFD simulation and modeling results. It is not
a licensed professional engineering stamp or design sign-off.
