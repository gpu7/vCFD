# laminar-elbow-90-3d

Case Study #4. Steady laminar flow through an independent demo 90-degree pipe elbow. **Independent demo geometry** built from published pipe dimensions only. No vendor CAD is used.

The fluid volume is a plain-bore circular tube. Dimensions follow NPS 1 Schedule 40 (ASME B36.10M): OD 33.40 mm, wall 3.38 mm, ID 26.64 mm. The centerline bend radius is the ASME B16.9 long-radius value 1.5 × NPS = 38.1 mm. Straight legs are added for a sensible internal-flow demo: inlet 5 D = 133.2 mm, matching the 0.05 Re D laminar entry-length scale at Re = 100, and outlet 10 D = 266.4 mm for recovery after the bend.

`scripts/generate_elbow_stl.py` writes the metre-scale STL patches in `constant/triSurface/`. The committed STLs are the source geometry.

## Geometry and mesh

Inlet axis is +x. The 90-degree bend turns the flow onto +y. Patches are `inlet`, `outlet`, and `walls`.

| Item | Value |
| --- | --- |
| ID / bend radius | 26.64 mm / 38.1 mm |
| Inlet / outlet legs | 133.2 mm / 266.4 mm |
| Centerline length | 459.45 mm |
| Mesh | uniform background about 0.75 mm, `snappyHexMesh`, surface level (0 0), 2 wall layers |
| Local v2506 CPU `checkMesh` | Mesh OK, 732,602 cells, max non-orthogonality 44.28, max skewness 0.584, concave cell check OK |

The uniform background avoids coarse-to-fine refinement transitions, which produced concave cells on a similar plain-bore elbow.

## Flow

Same fluid and laminar `simpleFoam` conventions as Case Study #1. `nu = 0.01` m²/s. Inlet speed 37.53753754 m/s so Re_D = U D / nu = 100. Dean number De = Re √((D/2) / Rc) ≈ 59.13.

CPU dictionaries (`GAMG` / `PBiCG`) use the Case Study #1 R4/R5 settings: corrected Laplacian and snGrad schemes, two non-orthogonal correctors, residualControl p 1e-7 and U 1e-8. `controlDict.gpu` and `fvSolution.gpu` are the petsc4Foam CUDA copies.

## Run from the MCP tools

1. `create_case` with `project` `laminar-elbow-90-3d` and `classification="public_demo"`. Leave `template` unset.
2. `generate_mesh`.
3. `check_mesh`.
4. `start_solver` with `backend="gpu"` for the production solve, or `backend="local"` for a CPU smoke run.
5. `get_job_status` until the job is finished.
6. `build_run_artifacts`.
7. `paraview_capture` with `preset="deliverables"`.
8. `archive_case_results` with `deliverables=True` and `confirm=true`.

## Status

Production GPU solve archived 31 December 2026: [`results/2026-12-31_gpu_run/`](results/2026-12-31_gpu_run/RESULTS.md). Workspace case `elbow90` on EC2 `openfoam-gpu` (`g4dn.xlarge`, Tesla T4, `vcfd-openfoam-cuda:v2506`). `checkMesh` passed on 732,602 cells (Mesh OK). `simpleFoam` converged in 964 iterations. Solver ClockTime was 1823 s. Inlet and outlet `phi` sums were −0.0208468479 and +0.0208468479 m³/s. Area-averaged kinematic inlet pressure was 9725.30617 and outlet pressure was 0.

## Results

- `2026-12-31` `gpu_run`: [`results/2026-12-31_gpu_run/RESULTS.md`](results/2026-12-31_gpu_run/RESULTS.md)
