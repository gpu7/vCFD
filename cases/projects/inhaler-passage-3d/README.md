# inhaler-passage-3d

Case Study #3 for the guarded CPU vs CPU+GPU campaign. **Idealized, illustrative geometry — not a specific commercial device.**

Two tangential inlets feed a swirl chamber. The flow leaves through a central nozzle. The CAD was built in-house with CadQuery and exported as STEP and STL.

## Geometry and mesh route

| Item | Value |
| --- | --- |
| Chamber diameter / height | 16 mm / 10 mm |
| Nozzle diameter / length | 6 mm / 18 mm |
| Tangential inlets | two, 4 mm × 4 mm, 14 mm long |
| Inlet offset | 6 mm from the chamber axis |
| Mesh | background `blockMesh` + `snappyHexMesh`, no layers |

`cad/inhaler-passage.step` and `cad/inhaler-passage.stl` are the source geometry. Patch STLs are in `constant/triSurface/`.

Local OpenFOAM v2506 `snappyHexMesh` + `checkMesh`:

| Level | Background | Surface level | Cells | checkMesh |
| --- | --- | --- | --- | --- |
| 100k | 64 × 30 × 44 | (2 2) | 117,756 | Mesh OK |
| 300k | 88 × 40 × 60 | (2 3) | 314,964 | Mesh OK |
| 1M | 86 × 40 × 60 | (3 3) | 990,220 | Mesh OK |

CAD export on this VM took about 0.05 s. The 100k CAD-to-mesh compute time (`blockMesh` + `snappyHexMesh` + `checkMesh`) was about 22 s. The 300k mesh took about 147 s and the 1M mesh about 209 s. The campaign harness records mesh time separately from solve time. A 5-iteration dictionary check accepted `simpleFoam`.

## Flow

Steady laminar `simpleFoam`. Air `nu = 1.5e-5` m²/s, `rho = 1.2` kg/m³. Both inlets are 1.0 m/s. Continuity gives a nozzle speed near 1.13 m/s, so nozzle Re ≈ 450. Real inhaler flow is typically turbulent; this case uses a reduced laminar flow rate.

CPU dictionaries (`GAMG` / `PBiCG`) are the committed defaults. `controlDict.gpu` and `fvSolution.gpu` are the petsc4Foam CUDA copies.

## Campaign

```bash
export VCFD_GPU_MAX_RUNTIME_SEC=1200
export PETSC_OPTIONS="-use_gpu_aware_mpi 0"
./scripts/campaign-benchmark.sh plan --study 3
./scripts/campaign-benchmark.sh run --study 3 --backend docker
```

## Results

GPU campaign on 23 December 2026. **Idealized and illustrative geometry — not a specific commercial device.** Full write-up: [`results/2026-12-23_gpu_campaign/RESULTS.md`](results/2026-12-23_gpu_campaign/RESULTS.md). Figures: [`inhaler_geometry.png`](results/2026-12-23_gpu_campaign/inhaler_geometry.png), [`inhaler_velocity_slice.png`](results/2026-12-23_gpu_campaign/inhaler_velocity_slice.png), [`inhaler_swirl.png`](results/2026-12-23_gpu_campaign/inhaler_swirl.png), [`c3_residual_and_pressure_history.png`](results/2026-12-23_gpu_campaign/c3_residual_and_pressure_history.png).

The 100k serial CPU mesh passed `checkMesh` (117,756 cells, 35.1 s). Steady laminar `simpleFoam` reached the 2,000-iteration cap without converging: residuals plateaued near p 0.22–0.30 and U 0.02–0.06, and pressure drop oscillated between 7.29 and 8.26 Pa (mean 7.75 Pa, 7.90 Pa at iteration 2000). `run.json` records a 1,200 s wall-clock stop at iteration 1314 because the harness `_solve_monitored` O(N²) log parser lagged after the solver had already finished iteration 2000 in about 695 s.

## Status

GPU campaign 2026-12-23: 100k serial CPU mesh OK; `simpleFoam` unconverged at the 2000-iteration cap. See Results.
