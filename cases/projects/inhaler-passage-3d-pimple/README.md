# inhaler-passage-3d-pimple

**Case Study #3b.** Laminar transient `pimpleFoam` variant of Case Study #3, [`inhaler-passage-3d`](../inhaler-passage-3d/README.md). **Idealized, illustrative geometry — not a specific commercial device.**

Same CadQuery STEP/STL geometry, patch STLs, background `blockMesh`, and `snappyHexMesh` setup as the steady case. The solver is OpenFOAM v2506 `pimpleFoam` with adaptive time-stepping. `endTime` 0.4 s is about 6–7 chamber residence times at the reduced laminar inlet speed.

## Geometry and mesh route

| Item | Value |
| --- | --- |
| Chamber diameter / height | 16 mm / 10 mm |
| Nozzle diameter / length | 6 mm / 18 mm |
| Tangential inlets | two, 4 mm × 4 mm, 14 mm long |
| Inlet offset | 6 mm from the chamber axis |
| Mesh | background `blockMesh` + `snappyHexMesh`, no layers |

`cad/inhaler-passage.step` and `cad/inhaler-passage.stl` are the source geometry. Patch STLs are in `constant/triSurface/`. The committed dictionaries use the 100k campaign mesh: background 64 × 30 × 44, surface level (2 2), about 118,000 cells.

## Flow

Laminar transient `pimpleFoam`. Air `nu = 1.5e-5` m²/s, `rho = 1.2` kg/m³. Both inlets are 1.0 m/s. Continuity gives a nozzle speed near 1.13 m/s, so nozzle Re ≈ 450. Real inhaler flow is typically turbulent; this case uses a reduced laminar flow rate.

| Setting | Value |
| --- | --- |
| application | `pimpleFoam` |
| endTime | 0.4 s |
| deltaT | 1e-5 s |
| adjustTimeStep | yes |
| maxCo | 1.0 |
| maxDeltaT | 1e-3 s |
| writeInterval | 0.02 s |

CPU dictionaries (`GAMG` / `PBiCG`) are the committed defaults. `controlDict.gpu` and `fvSolution.gpu` are the petsc4Foam CUDA copies used on `openfoam-gpu`.

## Voice workflow

Create a public demo from this project, then mesh, check, solve, and summarize:

1. `create_case` with `project` `inhaler-passage-3d-pimple` and `classification="public_demo"`.
2. `generate_mesh` (`snappyHexMesh`).
3. `check_mesh`.
4. `start_solver` with `backend="auto"` (GPU when `openfoam-gpu` is reachable).
5. `get_job_status` until finished.
6. `summarize_results`.

Do not call `set_pipe_parameters` or `compare_to_analytical`. This is not a Hagen–Poiseuille validation case.

## Status

GPU `pimpleFoam` run archived 28 December 2026: [`results/2026-12-28_gpu_pimple_0p4s/`](results/2026-12-28_gpu_pimple_0p4s/RESULTS.md). Workspace case `inhaler_pimple` on EC2 `openfoam-gpu` (`g4dn.xlarge`, Tesla T4). `checkMesh` passed on 117,756 cells (Mesh OK). The solve reached `endTime` 0.4 s and wrote 20 time directories from 0.02 s to 0.4 s. Archived `postProcessing` records area-average kinematic pressure on `inletLeft`, `inletRight`, and `outlet`. `log.pimpleFoam` was not archived. Case-study page: `web/cases/inhaler-passage-3d-pimple/`.

## Results

- `2026-12-28` `gpu_pimple_0p4s`: [`results/2026-12-28_gpu_pimple_0p4s/RESULTS.md`](results/2026-12-28_gpu_pimple_0p4s/RESULTS.md)
