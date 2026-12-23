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
| 1M | 96 × 44 × 66 | (3 3) | 1,264,956 | Mesh OK |

CAD export on this VM took about 0.05 s. The 100k CAD-to-mesh compute time (`blockMesh` + `snappyHexMesh` + `checkMesh`) was about 22 s. The 300k mesh took about 147 s and the 1M mesh about 244 s. The campaign harness records mesh time separately from solve time. A 5-iteration dictionary check accepted `simpleFoam`.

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
