# laminar-pipe-flow-case2-3d-gpu

Smoke test derived from `cases/projects/laminar-pipe-flow-case2-3d`. It exists so a voice agent can create the case and run it to completion with no errors. It is not a validation case. The mesh, boundary conditions, laminar `simpleFoam` setup, and `fvSolution` residual target are the same as the source. Only the stop time is shorter.

`system/controlDict` and `system/fvSolution` stay the CPU path (GAMG and PBiCG). `create_case` copies them unchanged. `system/controlDict.gpu` and `system/fvSolution.gpu` add `libs (petscFoam);` and PETSc CUDA (`mat_type aijcusparse`). petsc4Foam builds the vectors from that matrix type. The GPU worker copies those over the unpacked case only when `VCFD_OPENFOAM_GPU_IMAGE` is set. End time stays 20.

## Source

`laminar-pipe-flow-case2-3d`: full 3D circular pipe, radius 0.5 m, diameter 1.0 m, length 10 m, five-block O-grid, 50,000 cells, Re_D = 100, `nu` 0.01 m²/s, inlet `(1 0 0)` m/s.

## Shortened controlDict

| Setting | This project | Source |
| --- | --- | --- |
| application | simpleFoam | simpleFoam |
| endTime | 20 | 1000 |
| deltaT | 1 | 1 |
| writeInterval | 10 | 10 |

With `deltaT` 1, `endTime` 20 is at most 20 SIMPLE iterations. Fields are written at 10 and at 20. `fvSolution` `residualControl` stays `1e-4`. If the residuals have not reached that target, the run still stops at time 20.

Create it with `create_case` and `project` set to `laminar-pipe-flow-case2-3d-gpu`. Leave `template` unset. Do not call `set_pipe_parameters`.
