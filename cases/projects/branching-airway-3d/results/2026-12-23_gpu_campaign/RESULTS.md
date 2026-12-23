# branching-airway-3d — GPU campaign 2026-12-23

Case Study #2 of the guarded CPU vs CPU+GPU campaign. **Idealized and illustrative geometry — not patient-specific clinical data.**

This is a 3-D trachea-like parent tube that splits into two bronchi-like daughters, with a rounded carina. It is not a patient scan and it is not a clinical model.

Live solves ran on EC2 `openfoam-gpu` (`g4dn.xlarge`, Tesla T4) in `vcfd-openfoam-cuda:v2506`. Hourly list price $0.526/hr, us-east-1, recorded 2026-12-23. Steady laminar `simpleFoam`. Air `nu = 1.5e-5` m²/s, `rho = 1.2` kg/m³. Inlet speed 0.5 m/s, parent Re = 600.

Headline speedup uses the 4-rank parallel CPU baseline.

## Headline

| Mesh | Cells | GPU vs 4-rank | GPU vs serial | Notes |
| --- | --- | --- | --- | --- |
| 100k | 136,490 | **1.30x** | 1.13x | 3/3 converged in every mode |
| 300k | 262,361 | **1.00x** | **1.20x** | GPU matches 4-rank; 1.20x vs serial |
| 1M | 908,618 | — | — | serial CPU baseline only |

- Left/right flow split is 0.500 / 0.500 on every converged run. Mass balance is about 1e-8.
- Inlet-to-outlet pressure drop is 0.4115 Pa at 100k, 0.4157 Pa at 300k, and 0.4164 Pa at 1M serial.
- CPU vs GPU pressure-drop agreement is within 1.2e-5 relative.
- Carina-box vorticity rises with mesh: 100k median 155 s⁻¹, p95 1116 s⁻¹; 300k GPU median 175 s⁻¹, p95 1585 s⁻¹; 1M median 222 s⁻¹, p95 2758 s⁻¹. Maxima are degenerate-cell artifacts; use the percentiles.
- 1M parallel CPU and 1M GPU were not run. Remaining campaign budget was reserved for Case Study #3. After the 1M serial run, 1828 s remained of the 10800 s cap. One 1M serial run took 1240 s wall, so at most one more 1M run could fit, and only if it was no slower than serial.

## Timing

Solve seconds are the median of converged repeats. Cost is median solver wall-clock times $0.526/hr. Mesh time is `snappyHexMesh` plus `checkMesh` on the campaign copy.

| Mesh | Mode | Converged | Iters | Mesh s | Solve s | Speedup vs 4-rank | Speedup vs serial | Cost $/solve | Offload | GPU % | VRAM MiB | Δp Pa |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 100k | serial CPU | 3/3 | 119 | 47.5 | 47.1 |  |  | 0.0069 |  |  |  | 0.4115 |
| 100k | 4-rank CPU | 3/3 | 119 | 46.1 | 54.2 |  |  | 0.0079 |  |  |  | 0.4115 |
| 100k | GPU | 3/3 | 120 | 46.2 | 41.5 | 1.30 | 1.13 | 0.0061 | True | 44 | 527 | 0.4115 |
| 300k | serial CPU | 3/3 | 129 | 89.5 | 105.5 |  |  | 0.0154 |  |  |  | 0.4157 |
| 300k | 4-rank CPU | 3/3 | 129 | 95.8 | 87.8 |  |  | 0.0128 |  |  |  | 0.4157 |
| 300k | GPU | 3/3 | 132 | 94.4 | 88.1 | 1.00 | 1.20 | 0.0129 | True | 55 | 927 | 0.4157 |
| 1M | serial CPU | 1/1 | 187 | 356.1 | 811.7 |  |  | 0.1186 |  |  |  | 0.4164 |

At 100k, 4-rank CPU (54.2 s) is slower than serial (47.1 s). GPU is 41.5 s, 1.30x vs 4-rank. At 300k, GPU 88.1 s and 4-rank 87.8 s are the same within noise (0.997x). GPU is 1.20x vs serial 105.5 s. GPU iterations at 300k are 132 vs 129 on CPU.

The 1M serial solve took 811.7 s, over the 10 minute target. Wall time including mesh was 1240 s. `within_target` is false on that run record. `checkMesh` passed, 908,618 cells.

`timing.md`, `timing.csv`, and `timing.json` are the campaign tables and cover all three studies.

## Flow split and pressure drop

Every converged run recorded left/right split 0.500 / 0.500. Representative values from the run records:

| Mesh | Mode | Left | Right | Mass balance rel | Δp Pa |
| --- | --- | --- | --- | --- | --- |
| 100k | serial CPU | 0.500019 | 0.499981 | 1.3e-07 | 0.411545 |
| 100k | GPU | 0.500013 | 0.499987 | 1.7e-08 | 0.411541 |
| 300k | serial CPU | 0.499968 | 0.500032 | 1.1e-16 | 0.415677 |
| 300k | GPU | 0.499956 | 0.500044 | 8.4e-09 | 0.415682 |
| 1M | serial CPU | 0.499967 | 0.500033 | 7.6e-08 | 0.416371 |

The daughters are geometrically symmetric, so a 0.500 / 0.500 split is the expected laminar result on this idealized Y.

## CPU vs GPU agreement

From `timing.md`:

| Mesh | CPU Δp | GPU Δp | Δp rel | CPU Umax | GPU Umax | U rel |
| --- | --- | --- | --- | --- | --- | --- |
| 100k | 0.412 | 0.412 | 1.195e-05 | 0.889 | 0.889 | 3.529e-07 |
| 300k | 0.416 | 0.416 | 1.172e-05 | 0.884 | 0.884 | 7.324e-06 |

Pressure-drop agreement is within 1.2e-5 relative. GPU offload was confirmed on every counted GPU solve.

## Carina vorticity

ParaView point vorticity in a box near the carina, from the campaign summary. Maxima sit on degenerate cells; the median and 95th percentile are the reported trend.

| Mesh | Median (s⁻¹) | 95th percentile (s⁻¹) |
| --- | --- | --- |
| 100k | 155 | 1116 |
| 300k GPU | 175 | 1585 |
| 1M serial | 222 | 2758 |

Both percentiles rise as the mesh is refined.

## Why 1M parallel and GPU were not run

After Case Study #2 serial 1M, 1828 s remained of the campaign cap. The 1M serial wall time was 1240 s. Remaining budget was reserved for Case Study #3, so 1M 4-rank CPU and 1M GPU were not started.

## Figures

300k GPU solve, converged at iteration 132. Geometry is idealized and illustrative.

![Idealized airway geometry, 300k mesh](airway_geometry.png)

![Velocity magnitude on y = 0, 300k GPU](airway_velocity_slice.png)

![Vorticity magnitude near the carina, 300k GPU](airway_carina_vorticity.png)

## What this folder holds

| File | Role |
| --- | --- |
| `RESULTS.md` | This write-up |
| `timing.md`, `timing.csv`, `timing.json` | Campaign timing tables |
| `airway_geometry.png`, `airway_velocity_slice.png`, `airway_carina_vorticity.png` | ParaView figures |
| `campaign_run_records/` | Per-run JSON records for Case Study #2 |

Root `.gitignore` ignores every `results/` directory. `cases/projects/.gitignore` treats a path segment that starts with a digit as a solved time directory, which also matches `2026-12-23_gpu_campaign`. Both files have a negation for this folder. Solved time directories, VTK, `postProcessing/`, and solver logs stay out of Git.

## Missing from this record

- Solved time directories and `constant/polyMesh` are not committed.
- Solver logs are not committed.
- 1M 4-rank and 1M GPU fields were not produced.
