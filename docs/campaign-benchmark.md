# CPU vs CPU+GPU campaign harness

This is the shared guarded harness for the three internal-airflow case studies. Case Study #1 is the existing 3-D laminar pipe `laminar-pipe-flow-case2-3d`. Case Study #2 is the idealized branching airway `branching-airway-3d`. Case Study #3 is the idealized inhaler swirl passage `inhaler-passage-3d`.

Live solves run on `openfoam-gpu` (`g4dn.xlarge`, 4 vCPUs, Tesla T4) in the CUDA image `vcfd-openfoam-cuda:v2506`. The Mac Docker CPU path is unchanged. `scripts/verify-gpu-solve.sh` still swaps in `.gpu` dictionaries for the existing GPU smoke check.

Do not start instances from this harness. Unit tests use the mock backend.

## Modes

All three modes use the same image, case, mesh, schemes, and `residualControl`.

| Mode | Dictionaries | Parallel | GPU |
| --- | --- | --- | --- |
| `cpu-serial` | committed GAMG / PBiCG | serial `simpleFoam` | off, `--gpus` omitted |
| `cpu-parallel` | committed GAMG / PBiCG | 4-rank `mpirun --allow-run-as-root --use-hwthread-cpus` | off, `--gpus` omitted |
| `cpu-gpu` | `controlDict.gpu` / `fvSolution.gpu` (petsc4Foam, `aijcusparse`, `p` CG+GAMG, `U` BiCG+Jacobi) | serial | `--gpus all`, `offload_confirmed` recorded |

Headline speedup uses the 4-rank parallel CPU baseline. Serial CPU is also reported.

The wrapper sources OpenFOAM bashrc before `set -e` and passes `PETSC_OPTIONS` default `-use_gpu_aware_mpi 0`. `scripts/campaign-benchmark.sh` finds `uv` in `~/.local/bin` when a non-interactive SSH `PATH` omits it, then falls back to `.venv` or `PYTHONPATH=src`. CPU+GPU runs poll `nvidia-smi` and record peak utilization and VRAM. `offload_confirmed` is true only when the log shows a PETSc linear solve, the campaign solve converged, and `nvidia-smi` listed `simpleFoam` as a GPU compute process with nonzero GPU memory. An aborted GPU solve is not confirmed. The live solver log does not print the CUDA matrix type. After a solve, inlet-to-outlet pressure drop is taken from inlet and outlet patch values, including a `zeroGradient` inlet with no stored `value`. For the laminar pipe, the harness also records the fully developed pressure-gradient drop from the 8 m to 9 m window, scaled to the 10 m length, and compares that developed drop with Hagen–Poiseuille. The inlet-to-outlet drop includes entrance development from the uniform inlet. Max / centerline speed comes from `U`. The committed CPU dictionaries stay the defaults. After each container step the harness returns case files to the host user, and a rerun of the same study/mesh/mode/repeat can replace a leftover root-owned case without sudo.

## Guardrails

- 3-D steady laminar `simpleFoam` internal airflow only
- Mesh ladder: Case Study #1 is 50k, then about 100k, 300k, and 1M. Studies #2 and #3 start at about 100k
- Advance only if the previous size finished within 10 minutes
- Target about 10 minutes per solve. Hard wall-clock kill at 20 minutes (`VCFD_GPU_MAX_RUNTIME_SEC=1200`)
- Iteration cap 2000
- Early stop on NaN/Inf, residuals rising about 100x from their minimum, or continuity blow-up. The rise test uses the first linear solve of each field in a SIMPLE iteration, so a tiny non-orthogonal corrector residual does not trip the guard. An early stop or the 20-minute kill stops the named Docker container, and that elapsed time is charged to the campaign budget.
- Campaign budget about 2 hours of `openfoam-gpu` compute for all three cases combined
- `checkMesh` must pass before solving
- At least 3 timed solves per mode per mesh when the campaign cap allows. The 2-hour cap wins
- A cap stops the campaign. Failed runs are not retried

Mesh time and solve time are recorded separately.

## Commands on openfoam-gpu

```bash
cd ~/vCFD
git pull origin master
export VCFD_GPU_MAX_RUNTIME_SEC=1200
export PETSC_OPTIONS="-use_gpu_aware_mpi 0"

./scripts/campaign-benchmark.sh plan --study 1
./scripts/campaign-benchmark.sh run --study 1 --backend docker
./scripts/campaign-benchmark.sh table --runs cases/workspace/campaign/runs --out cases/workspace/campaign/results
```

One guarded solve:

```bash
./scripts/campaign-benchmark.sh run-one --study 1 --mesh 50k --mode cpu-serial --repeat 1 --backend docker
./scripts/campaign-benchmark.sh run-one --study 1 --mesh 50k --mode cpu-parallel --repeat 1 --backend docker
./scripts/campaign-benchmark.sh run-one --study 1 --mesh 50k --mode cpu-gpu --repeat 1 --backend docker
```

Figures, after a solved case is in the workspace:

```bash
./scripts/campaign-benchmark.sh figures --out cases/workspace/campaign/results --case-foam cases/workspace/campaign/CASE/case.foam
/usr/bin/pvbatch scripts/pvbatch/pipe_axial_slice.py CASE.foam axial_ux.png
/usr/bin/pvbatch scripts/pvbatch/pipe_outlet_profile.py CASE.foam outlet_ux.png
```

Live runs stay in gitignored `cases/workspace/`. Committed notes go in `cases/projects/<name>/results/<date>_<label>/`. Do not commit solved time directories, VTK, `postProcessing`, or large binaries.

Hourly cost uses g4dn.xlarge Linux on-demand in us-east-1 at $0.526/hour, recorded 2026-12-23. That is a list price, not a bill.

## Case Study #1

The committed pipe keeps the CPU dictionaries (`endTime` 1000, GAMG / PBiCG) and the 50,000-cell O-grid. GPU dictionaries sit beside them so a converged CPU+GPU run is possible. The earlier GPU smoke case `laminar-pipe-flow-case2-3d-gpu` still stops at iteration 20 and is not a benchmark.

The harness copies the project into `cases/workspace/campaign/`, scales the O-grid, and sets `endTime` 2000 on that copy. Compare with Hagen–Poiseuille after a converged solve.

## Case Study #2

`branching-airway-3d` is an idealized 3-D trachea splitting into two bronchi. **Idealized, illustrative geometry — not patient-specific clinical data.** Parent diameter 18 mm and length 100 mm; daughters 12 mm and 60 mm; 65° between daughters; 2.5 mm rounded carina. Mesh route: in-house STL + `snappyHexMesh`. Parent Re = 600 at 0.5 m/s, `nu = 1.5e-5` m²/s.

```bash
./scripts/campaign-benchmark.sh plan --study 2
./scripts/campaign-benchmark.sh run --study 2 --backend docker
./scripts/campaign-benchmark.sh figures --study 2 --out cases/workspace/campaign/results --case-foam cases/workspace/campaign/CASE/case.foam
/usr/bin/pvbatch scripts/pvbatch/airway_geometry.py CASE.foam airway_geometry.png
/usr/bin/pvbatch scripts/pvbatch/airway_velocity_slice.py CASE.foam airway_velocity_slice.png
/usr/bin/pvbatch scripts/pvbatch/airway_carina_vorticity.py CASE.foam airway_carina_vorticity.png
```

## Case Study #3

`inhaler-passage-3d` is an idealized swirl chamber with two tangential inlets and a central nozzle. **Idealized, illustrative geometry — not a specific commercial device.** Chamber diameter 16 mm, nozzle diameter 6 mm. CAD route: in-house CadQuery STEP/STL, then `snappyHexMesh`. Nozzle Re ≈ 450 at inlet 1.0 m/s, `nu = 1.5e-5` m²/s.

```bash
./scripts/campaign-benchmark.sh plan --study 3
./scripts/campaign-benchmark.sh run --study 3 --backend docker
./scripts/campaign-benchmark.sh figures --study 3 --out cases/workspace/campaign/results --case-foam cases/workspace/campaign/CASE/case.foam
/usr/bin/pvbatch scripts/pvbatch/inhaler_geometry.py CASE.foam inhaler_geometry.png
/usr/bin/pvbatch scripts/pvbatch/inhaler_velocity_slice.py CASE.foam inhaler_velocity_slice.png
/usr/bin/pvbatch scripts/pvbatch/inhaler_swirl.py CASE.foam inhaler_swirl.png
```


