# branching-airway-3d

Case Study #2 for the guarded CPU vs CPU+GPU campaign. **Idealized, illustrative geometry — not patient-specific clinical data.**

This is a 3-D trachea-like parent tube that splits into two bronchi-like daughters, with a rounded carina. It is not a patient scan and it is not a clinical model.

## Geometry and mesh route

Parametric `blockMesh` of a rounded Y-junction was judged impractical for a quality hex mesh. The route used here is an in-house signed-distance surface, written as STL patches, then `snappyHexMesh`.

| Item | Value |
| --- | --- |
| Parent diameter / length | 18 mm / 100 mm |
| Daughter diameter / length | 12 mm / 60 mm |
| Angle between daughters | 65° |
| Carina blend | 2.5 mm smooth union |
| Inlet | `inlet` at z = 0, parent axis +z |
| Outlets | `outletLeft`, `outletRight` |
| Walls | `walls`, no-slip |
| Mesh | background `blockMesh` + `snappyHexMesh`, no layers |

The STL patches live in `constant/triSurface/`. `scripts/generate_airway_stl.py` regenerates them when numpy and scikit-image are available. The committed files are the source geometry.

Local OpenFOAM v2506 `snappyHexMesh` + `checkMesh` on this VM:

| Level | Background | Surface level | Cells | checkMesh |
| --- | --- | --- | --- | --- |
| 100k | 48 × 18 × 88 | (2 2) | 136,490 | Mesh OK |
| 300k | 64 × 24 × 116 | (2 2) | 262,361 | Mesh OK |
| 1M | 118 × 42 × 212 | (2 2) | 908,618 | Mesh OK |

## Flow

Steady laminar `simpleFoam`. Air `nu = 1.5e-5` m²/s, `rho = 1.2` kg/m³. Inlet speed 0.5 m/s, so parent Re = U D / nu = 600. Quiet-breathing tracheal Re is higher and not laminar; this case uses a reduced laminar flow rate.

CPU dictionaries (`GAMG` / `PBiCG`) are the committed defaults. `controlDict.gpu` and `fvSolution.gpu` are the petsc4Foam CUDA copies.

## Campaign

```bash
export VCFD_GPU_MAX_RUNTIME_SEC=1200
export PETSC_OPTIONS="-use_gpu_aware_mpi 0"
./scripts/campaign-benchmark.sh plan --study 2
./scripts/campaign-benchmark.sh run --study 2 --backend docker
```

See [docs/campaign-benchmark.md](../../../docs/campaign-benchmark.md).

## Results

GPU campaign on 23 December 2026. **Idealized and illustrative geometry — not patient-specific clinical data.** Full write-up: [`results/2026-12-23_gpu_campaign/RESULTS.md`](results/2026-12-23_gpu_campaign/RESULTS.md). Figures: [`airway_geometry.png`](results/2026-12-23_gpu_campaign/airway_geometry.png), [`airway_velocity_slice.png`](results/2026-12-23_gpu_campaign/airway_velocity_slice.png), [`airway_carina_vorticity.png`](results/2026-12-23_gpu_campaign/airway_carina_vorticity.png).

Live solves ran on EC2 `openfoam-gpu`. CPU+GPU vs 4-rank parallel CPU: 1.30x at 100k and 1.00x at 300k (1.20x vs serial at 300k). The 1M serial CPU baseline converged. Left/right flow split was 0.500 / 0.500. Pressure drop was 0.4115–0.4164 Pa. CPU vs GPU agreement was within 1.2e-5 relative. 1M parallel and GPU runs were not started; remaining budget was reserved for Case Study #3.

## Status

GPU campaign 2026-12-23 completed for 100k and 300k (CPU serial, 4-rank, and GPU) and for the 1M serial CPU baseline. See Results.
