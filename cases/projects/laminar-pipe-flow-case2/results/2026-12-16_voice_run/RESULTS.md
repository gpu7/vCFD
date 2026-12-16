# laminar-pipe-flow-case2 — voice run 2026-12-16

Validation evidence for the T2 planar laminar channel (`simpleFoam`, laminar, Re = 100). Collected read-only from the owner's MacBook Pro on Dec 16, 2026. The live case was not modified for this collection. Every figure below is the value recorded for this run. Nothing here was recomputed for this note.

The committed project was not run in place. The live run is `cases/workspace/channel2/` (`vcfd.json`: `"project": "laminar-pipe-flow-case2"`, solver `simpleFoam`, geometry `planar_channel`).

## Run

| Item | Value |
| --- | --- |
| Case created (`vcfd.json` mtime) | Dec 16, 2026 13:58:05 MST |
| Mesh written (`polyMesh` mtime) | Dec 16, 2026 13:59:09 MST |
| Solver job | `0ed04e5fa8c2` |
| Job state | finished, returncode 0 |
| Started | 14:00:04 MST |
| Finished | 14:00:05 MST |
| ParaView export | 14:02:42 MST |
| OpenFOAM | 2506 (Build `_615aae61-20250627`) |
| Exec | `simpleFoam` |
| Case path in the container | `/work/channel2` |
| Log clock | 21:00:04 UTC = 14:00:04 MST |
| Image | `opencfd/openfoam-default:2506` (id `d15feb78789b`) |

Job command:

```text
docker run --rm -v /Users/richardcasey/vcfd/cases/workspace:/work opencfd/openfoam-default:2506 ... cd '/work/channel2'; 'simpleFoam'
```

`log.simpleFoam` in this folder is the job stdout. There was no separate `log.simpleFoam` in the case directory.

## Settings as run

- Domain x [0, 10], y [-0.5, 0.5] (H = 1 m), z [0, 0.1]
- `blockMesh` 100 x 10 x 1, uniform grading; 1000 cells, 2222 points (owner header)
- Patches: top/bottom wall, inlet/outlet patch, front/back empty
- nu = 0.01; inlet U = (1 0 0) `fixedValue`; outlet U `zeroGradient`; walls no-slip; inlet p `zeroGradient`; outlet p `fixedValue` 0 (kinematic p)
- Re = U*H/nu = 100
- `simpleFoam` steady; `endTime` 1000, `deltaT` 1, `writeInterval` 10
- SIMPLE `residualControl` on p and U: 1e-4; relaxation p 0.3, U 0.7
- `div(phi,U)` bounded Gauss linear
- `controlDict` functions: `minmaxdomain` (`fieldMinMax`, ran) and `inMassFlow`, `outMassFlow`, `inPre`, `outMax` (type `surfaceRegion`)

OpenFOAM 2506 does not know function type `surfaceRegion`. The log contains 4 `Unknown function type surfaceRegion` warnings. Those four objects produced no output. They are unchanged in this record. See Follow-up.

## Dictionaries

No deviations. The SHA-256 of every dictionary and `0/` field (`system/*`, `constant/transportProperties`, `constant/turbulenceProperties`, `0/U`, `0/p`, `README.md`, `case.yaml`) matched between `cases/projects/laminar-pipe-flow-case2` and `cases/workspace/channel2`.

The run added time directories 10..100 and 108, `constant/polyMesh/*`, `postProcessing/`, `VTK/`, `channel2.foam`, and `vcfd.json`. Those field, mesh, and VTK files are not in this folder.

At collection, `case.yaml` in both the project and the workspace still said `status: inputs imported, not yet run`.

## Convergence

`SIMPLE solution converged in 108 iterations`. Final time directory 108. `ExecutionTime` 0.33 s.

Final (iteration 108) initial residuals, all below 1e-4:

| Field | Initial residual |
| --- | --- |
| Ux | 3.513443e-05 |
| Uy | 9.9603816e-05 |
| p | 1.1547183e-05 |

Cumulative continuity error at 108: 1.1895418e-06.

Written time directories: 0, 10, 20, ..., 100, 108. Per-iteration residuals: `analysis/residuals.csv`.

## Analytical reference

Planar Poiseuille, U_mean = 1, H = 1, nu = 0.01:

- u_max = 1.5 m/s
- u(y) = 1.5*(1-(y/0.5)^2)
- dp = 12*nu*L*U/H^2 = 1.2 (kinematic)
- dp/dx = -0.12

These figures were computed on the run machine from `108/U`, `108/p`, and the mesh by `analysis/validate_channel.py` (output `analysis/validation.json`). The MCP `compare_to_analytical` tool was not used.

## Outlet profile

Outlet patch, `zeroGradient`, so the values are the adjacent cell values (x = 9.95 cell column).

| y (m) | Ux computed | Ux analytical | rel. diff |
| --- | --- | --- | --- |
| -0.45 | 0.29493207 | 0.285 | +3.485% |
| -0.35 | 0.7663365 | 0.765 | +0.175% |
| -0.25 | 1.1187286 | 1.125 | -0.557% |
| -0.15 | 1.3521146 | 1.365 | -0.944% |
| -0.05 | 1.4679355 | 1.485 | -1.149% |
| 0.05 | 1.4679355 | 1.485 | -1.149% |
| 0.15 | 1.3521146 | 1.365 | -0.944% |
| 0.25 | 1.1187286 | 1.125 | -0.557% |
| 0.35 | 0.76633643 | 0.765 | +0.175% |
| 0.45 | 0.29493203 | 0.285 | +3.485% |

- Max Ux (near centreline, cells at y = ±0.05): **1.4679355 m/s**
  - vs analytical centreline 1.5: **-2.14%**
  - vs analytical at the cell centres y = ±0.05 (1.485): -1.15%
- Outlet mean Ux: 1.0000094 m/s (mass conserved)
- Profile max absolute error vs the parabola: 0.01706 m/s = **1.14% of u_max** (at y = ±0.05); L2 relative error 1.00%
- The profile is still developing from the uniform inlet. Max profile error falls from 42% at x = 0.05 to ~1.15% by x ≈ 7.5 and stays there (`analysis/validation.json` stations).

The exact solution of the 2nd-order finite-volume scheme on this 10-cell uniform mesh (wall gradient over h/2) is u = [50, 130, 190, 230, 250, 250, 230, 190, 130, 50]/170, peak 1.470588, dp/dx -0.117647. The computed outlet profile is within 0.0027 m/s (0.18% of 1.5) of that discrete solution, so the ~1–2% deficit vs the continuum parabola is consistent with the coarse 10-cell cross-stream mesh.

## Pressure

- Inlet patch mean p (`zeroGradient`, first cell column x = 0.05): 1.5328584
- Outlet patch p (`fixedValue`): 0
- **Inlet-to-outlet pressure drop: 1.5329 vs analytical 1.2, +27.7%.** The inlet is uniform U = 1, and the developing entry region adds extra pressure loss, so this drop is larger than the fully developed analytical drop.
- Cell-column means: x=0.05 -> 1.53286, x=9.95 -> 0.005907; drop 1.52695 vs 1.188 analytic over 9.9 m (+28.5%)
- Developed-region gradient (linear fit of column-mean p, x >= 5): **-0.11895 vs -0.12, -0.87%**; x >= 7: -0.11835 (-1.38%). Local slope for x > 8 is about -0.1183.
- Developed gradient extrapolated over L = 10 m: 1.1895 vs 1.2 (-0.87%)
- Field ranges at 108: p in [0.005869, 1.683456] (cell values), Ux max 1.4679355, max |Uy| 0.11153

## ParaView export

On the Mac: `/Users/richardcasey/vCFD/cases/workspace/channel2/channel2.foam` (empty marker, 14:02:42 MST), `VTK/` (`channel2_0` … `channel2_108` `.vtm` plus per-time `internal.vtu` and boundary `.vtp`), and `/Users/richardcasey/vCFD/cases/workspace/channel2_paraview.zip` (958,819 bytes, 168 entries, sha256 `cc45bf4c5e98b38ed2b6491627caf11a48560c59303426aeb2dca326a862f613`, zip test OK). The zip and VTK trees are not in Git.

## What this folder holds

| File | Role |
| --- | --- |
| `RESULTS.md` | This write-up |
| `log.simpleFoam` | Solver stdout for job `0ed04e5fa8c2` |
| `job.json` | Job record |
| `vcfd.json` | Workspace case metadata |
| `fieldMinMax.dat` | `minmaxdomain` output |
| `analysis/validate_channel.py` | Script that wrote the JSON and CSVs |
| `analysis/validation.json` | Structured comparison |
| `analysis/outlet_profile.csv` | Outlet Ux samples |
| `analysis/profile_x9.95_cells.csv` | x = 9.95 cell-column profile |
| `analysis/residuals.csv` | Per-iteration residuals |

`analysis/validate_channel.py` reads the mesh from a sibling `cases/workspace/channel2` layout used during collection. The mesh is not committed, so the script is the record of the calculation.

Root `.gitignore` ignores every `results/` directory. `cases/projects/.gitignore` treats a path segment that starts with a digit as a solved time directory, which also matches `2026-12-16_voice_run`. Both files have a negation for this folder only. `VTK/`, `postProcessing/`, `*.log`, `*.zip`, and solved time directories stay ignored.

## Missing from the run directory

- No `blockMesh` or `checkMesh` logs were found (no `log.*` files in the case; `.vcfd/jobs` holds only the `simpleFoam` job for `channel2`). Mesh quality metrics are therefore not available. The mesh is evidenced by `polyMesh` (1000 cells) only.
- No MCP summary or compare JSON for this run was found.
- The tutorial `surfaceRegion` monitors did not run, so their mass-flow and pressure output is absent.

## Follow-up

The four tutorial `surfaceRegion` function objects (`inMassFlow`, `outMassFlow`, `inPre`, `outMax`) are unknown in OpenFOAM v2506. The solver logged warnings and wrote no output from them. This record does not change `system/controlDict`.
