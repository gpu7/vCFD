# laminar-pipe-flow-case2-3d — GPU campaign 2026-12-23

Case Study #1 of the guarded CPU vs CPU+GPU campaign. Full 3-D circular pipe, laminar `simpleFoam`, Re_D = 100. Live solves ran on EC2 `openfoam-gpu` (`g4dn.xlarge`, Tesla T4) in `vcfd-openfoam-cuda:v2506`. Hourly list price $0.526/hr, g4dn.xlarge Linux on-demand in us-east-1, recorded 2026-12-23. That is a list price, not a bill.

Headline speedup uses the 4-rank parallel CPU baseline. Serial CPU is also reported. The committed project dictionaries were not edited. The harness copied the case into `cases/workspace/campaign/`, scaled the same O-grid, and set `endTime` 2000 on that copy.

The 17 December 2026 voice run remains in [`../2026-12-17_voice_run/RESULTS.md`](../2026-12-17_voice_run/RESULTS.md).

## Headline

CPU+GPU vs 4-rank parallel CPU, median solver wall-clock:

| Mesh | Cells | Speedup vs 4-rank | Speedup vs serial |
| --- | --- | --- | --- |
| 50k | 50,000 | **2.22x** | 1.54x |
| 100k | 99,710 | **2.39x** | 3.09x |
| 300k | 299,700 | **1.87x** | **5.18x** |

- 50k: GPU 17.5 s, 4-rank 39.0 s, serial 27.0 s. All converged modes stopped at 126 iterations.
- 100k: GPU 30.0 s, 4-rank 71.6 s, serial 92.7 s. 152 iterations.
- 300k: GPU 125.1 s, 4-rank 234.0 s, serial 647.7 s. 220 iterations.
- Hagen–Poiseuille: centerline 2.0 m/s; developed drop over 10 m is 3.2 Pa. Numerical centerline is 1.973 / 1.981 / 1.972 m/s at 50k / 100k / 300k. Developed drop is 3.296 / 3.295 / 3.297 Pa (+3.0%). Inlet-to-outlet drop is 4.020 / 4.035 / 4.073 Pa and includes entrance development from the uniform inlet.
- CPU vs GPU agreement is below 1e-6 relative on pressure drop and max speed.
- GPU offload confirmed on the counted GPU solves: `nvidia-smi` listed `simpleFoam` with nonzero GPU memory. Peak VRAM 259 / 395 / 979 MiB at 50k / 100k / 300k.
- 1M was skipped. The 300k serial solve median was 647.7 s, over the 10 minute serial target, so the mesh ladder did not advance.

## Host and modes

| Item | Value |
| --- | --- |
| Host | EC2 `openfoam-gpu`, `g4dn.xlarge` |
| GPU | Tesla T4, 15360 MiB, driver 580.196.07, CUDA 13.0 |
| Image | `vcfd-openfoam-cuda:v2506` |
| Rate | $0.526/hr, us-east-1, as of 2026-12-23 |
| cpu-serial | committed GAMG / PBiCG, serial `simpleFoam` |
| cpu-parallel | same CPU dictionaries, 4-rank `mpirun --allow-run-as-root --use-hwthread-cpus` |
| cpu-gpu | `controlDict.gpu` / `fvSolution.gpu` (petsc4Foam CUDA), `--gpus all` |

`timing.md`, `timing.csv`, and `timing.json` are the campaign tables. They cover all three studies. `summary.json` is the campaign rollup. `budget.json` is the compute ledger. This campaign used 8972 s of a 10800 s cap (3 hours for this run). `stopped` is false. 1828 s remained after Case Study #3.

## Timing

Solve seconds are the median of converged repeats. Cost is median solver wall-clock times $0.526/hr.

| Mesh | Mode | Converged | Iters | Mesh s | Solve s | Speedup vs 4-rank | Speedup vs serial | Cost $/solve | Offload | GPU % | VRAM MiB |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 50k | serial CPU | 3/3 | 126 | 1.3 | 27.0 |  |  | 0.0039 |  |  |  |
| 50k | 4-rank CPU | 3/5 | 126 | 1.3 | 39.0 |  |  | 0.0057 |  |  |  |
| 50k | GPU | 2/5 | 126 | 1.5 | 17.5 | 2.22 | 1.54 | 0.0026 | True (r4, r5) | 64 | 259 |
| 100k | serial CPU | 3/3 | 152 | 2.0 | 92.7 |  |  | 0.0136 |  |  |  |
| 100k | 4-rank CPU | 3/3 | 152 | 2.0 | 71.6 |  |  | 0.0105 |  |  |  |
| 100k | GPU | 3/3 | 152 | 2.2 | 30.0 | 2.39 | 3.09 | 0.0044 | True | 54 | 395 |
| 300k | serial CPU | 2/2 | 220 | 4.9 | 647.7 |  |  | 0.0946 |  |  |  |
| 300k | 4-rank CPU | 1/1 | 220 | 4.9 | 234.0 |  |  | 0.0342 |  |  |  |
| 300k | GPU | 1/1 | 220 | 5.2 | 125.1 | 1.87 | 5.18 | 0.0183 | True | 57 | 979 |

At 50k, 4-rank CPU is slower than serial (39.0 s vs 27.0 s). MPI launch overhead dominates that small mesh. From 100k upward, 4-rank is faster than serial.

`timing.csv` marks 50k GPU `offload_confirmed` as False because that column is the group flag across all five repeats. Repeats r4 and r5 converged with offload confirmed. Those two repeats are the 17.5 s median.

Diagnostic 50k runs, kept in the ledger and excluded from the medians:

- `c1-50k-cpu-gpu-r1`: `solver_failed` (PETSc CUDA SM error, iteration 2)
- `c1-50k-cpu-gpu-r2`, `r3`: solver converged in 126 iterations; flagged `offload_not_confirmed` (checker later fixed by PR #79)
- `c1-50k-cpu-parallel-r1`, `r2`: `solver_failed` (MPI launch; later fixed by PR #80 and PR #81)

300k 4-rank: `log.simpleFoam` `nProcs:1` on `decomposePar` and `reconstructPar`, and `nProcs:4` on `simpleFoam -parallel`. Four ranks confirmed.

## Hagen–Poiseuille

Analytical centerline is 2.0 m/s (2 × U_mean). Analytical developed drop over 10 m is 3.2 Pa at density 1 kg/m³. The developed drop is the 8 m to 9 m window gradient, scaled to 10 m. The inlet-to-outlet drop includes entry losses from the uniform inlet. Density is 1.

Values below are from the counted GPU repeats. CPU repeats match them to better than 1e-6 relative.

| Mesh | Centerline u (m/s) | vs 2.0 m/s | Inlet–outlet Δp (Pa) | Developed Δp (Pa) | Developed vs 3.2 Pa |
| --- | --- | --- | --- | --- | --- |
| 50k | 1.97310 | −1.34% | 4.01956 | 3.29560 | +2.99% |
| 100k | 1.98052 | −0.97% | 4.03487 | 3.29484 | +2.96% |
| 300k | 1.97211 | −1.39% | 4.07292 | 3.29705 | +3.03% |

The 50k developed drop 3.29560 Pa matches the 17 December voice-run `compare_to_analytical` windowed drop 3.29560 Pa. The nearest 50k cell centres sit at r = 0.035 m, where the analytic speed is 1.99 m/s, so part of the centerline gap is sampling. The 300k mesh still reports a max speed of 1.972 m/s.

## CPU vs GPU agreement

From `timing.md`. Relative difference is |GPU − CPU| / CPU.

| Mesh | CPU Δp | GPU Δp | Δp rel | CPU Umax | GPU Umax | U rel |
| --- | --- | --- | --- | --- | --- | --- |
| 50k | 4.02 | 4.02 | 3.732e-07 | 1.97 | 1.97 | 1.964e-13 |
| 100k | 4.03 | 4.03 | 9.016e-08 | 1.98 | 1.98 | 5.049e-08 |
| 300k | 4.07 | 4.07 | 4.371e-07 | 1.97 | 1.97 | 1.521e-07 |

All six relative differences are below 1e-6.

## GPU offload

Counted GPU solves recorded `offload_confirmed` true. Confirmation requires a PETSc linear solve, a converged campaign solve, and `nvidia-smi` listing `simpleFoam` as a GPU compute process with nonzero GPU memory.

| Mesh | Peak GPU % | Peak VRAM MiB | `simpleFoam` GPU memory |
| --- | --- | --- | --- |
| 50k (r4) | 54 | 259 | 256 MiB |
| 100k | 54 | 395 | recorded on the run |
| 300k | 57 | 979 | 976 MiB |

## Why 1M was skipped

The harness advances the mesh ladder only when the previous size finished within 10 minutes. The 300k serial CPU solve median was 647.7 s (645.0–650.3 s), over that 10 minute target. 1M was not started.

## Figures

300k GPU solve, converged at iteration 220.

![Axial Ux on the z = 0 plane, 300k GPU](axial_ux.png)

![Outlet Ux at x = 10 m, 300k GPU](outlet_ux.png)

![Campaign solve wall-clock](timing.svg)

`timing.svg` plots solve wall-clock for the campaign rows, including Case Study #2.

## What this folder holds

| File | Role |
| --- | --- |
| `RESULTS.md` | This write-up |
| `timing.md`, `timing.csv`, `timing.json` | Campaign timing tables |
| `summary.json` | Campaign rollup |
| `budget.json` | Compute ledger |
| `axial_ux.png`, `outlet_ux.png`, `timing.svg` | ParaView and timing figures |
| `campaign_run_records/` | Per-run JSON records for Case Study #1 |

Root `.gitignore` ignores every `results/` directory. `cases/projects/.gitignore` treats a path segment that starts with a digit as a solved time directory, which also matches `2026-12-23_gpu_campaign`. Both files have a negation for this folder. Solved time directories, VTK, `postProcessing/`, and solver logs stay out of Git.

## Missing from this record

- Solved time directories and `constant/polyMesh` are not committed.
- Solver logs are not committed.
- The ParaView Python scripts used to make the figures stay in the campaign archive; the committed figures are the PNG and SVG files.
