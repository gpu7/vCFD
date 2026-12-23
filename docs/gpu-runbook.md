# GPU worker runbook

The voice AMI `ami-0e0b252141e2c2dbf` stays the MCP control plane. GPU work runs on a separate x86_64 instance tagged `Role=gpu-worker`. Scripts live in `deploy/aws/gpu/`. They do not read the voice-host state file and they do not open port 8000.

`opencfd/openfoam-default:2506` has no CUDA. Mac and the voice AMI stay on that image with `VCFD_OPENFOAM_RUNTIME=cpu`. Do not set `runtime=gpu` for the native OpenFOAM 14 install on the long-lived host `i-0747d14f4bef95206`.

Prices in `stage_gpu_run` are approximate Linux on-demand rates for us-east-1 as of 2026-12-04. They are not a bill.

## CUDA image

Build `deploy/aws/gpu/Dockerfile.openfoam-cuda` and tag it `vcfd-openfoam-cuda:v2506`. The image compiles OpenFOAM v2506 (OpenFOAM.com, the same line as the CPU baseline) on `nvidia/cuda:12.4.1-devel-ubuntu22.04`, PETSc with `--with-cuda=1` and architectures `75,86,89` (T4 / g4dn, A10G / g5, L4 / g6), and `petsc4Foam` from `https://gitlab.com/openfoam/modules/external-solver` so `libs (petscFoam);` loads. PETSc `--with-cuda-arch=75,86,89` emits repeated `-arch=sm_XX` flags, and nvcc keeps only the last one. The image rewrites those flags to one `-gencode` per architecture and fails the build unless `cuobjdump` finds `sm_75`, `sm_86`, and `sm_89` in `libpetsc`. It is not a retag of `opencfd/openfoam-default:2506`. CI does not build this image. The Curle templates are not a claim that this image offloads `pimpleFoam`.

A PETSc-only rebuild on a host that already has the OpenFOAM layers cached does not recompile OpenFOAM. After `git pull`, rebuild with `./deploy/aws/gpu/build-gpu-image.sh --build`. Docker reuse stops at the PETSc layer. petsc4Foam then rebuilds against the new `libpetsc`. On a 4-vCPU host a PETSc CUDA compile of this size is typically on the order of tens of minutes, not an OpenFOAM rebuild.

```bash
./deploy/aws/gpu/build-gpu-image.sh --dry-run
./deploy/aws/gpu/build-gpu-image.sh --build
# Push only when you mean to, and only to VCFD_GPU_IMAGE_REPO:
# VCFD_GPU_IMAGE_REPO=ACCOUNT.dkr.ecr.us-east-1.amazonaws.com/vcfd-openfoam-cuda:v2506 \
#   ./deploy/aws/gpu/build-gpu-image.sh --push
```

No arguments exits 2. `--dry-run` prints the build command and does not run it. The context is `deploy/aws/gpu` only. When `docker buildx` is installed the command is `docker buildx build --load` with `DOCKER_BUILDKIT=1`. Otherwise it is `docker build`. On Ubuntu: `sudo apt-get install -y docker-buildx-plugin || sudo apt-get install -y docker-buildx`.

`ronnyjiang/openfoam_petsc:latest` is a legacy smoke-test fallback only. It is CUDA 11.4 and was built for `sm_75` and `sm_86`. It has no L4 `sm_89`. Do not use it for g6.

Set `VCFD_OPENFOAM_GPU_IMAGE` to `vcfd-openfoam-cuda:v2506` or that ECR URI after the image exists. Leave it empty on Mac. An empty value still probes `nvidia-smi` inside `nvidia/cuda:12.4.1-base-ubuntu22.04` and does not start the solver.

## What the worker runs

The solver is the case `application` (`simpleFoam` for `laminar-pipe-flow-case2-3d-gpu`, `pimpleFoam` for the Curle templates). A fresh run is `blockMesh && checkMesh && $SOLVER` even when the archive already contains a mesh. `--restart` runs the solver only.

When the GPU image is set and the case contains `system/controlDict.gpu` and `system/fvSolution.gpu`, the worker copies those onto the unpacked case. The git project keeps the CPU GAMG/PBiCG dictionaries. `create_case` on the Mac does not swap them in. The pipe smoke dictionaries request `solver petsc` and `mat_type aijcusparse` on `p` and `U`. petsc4Foam creates the solution vectors from that CUDA matrix, so a prefixed `vec_type cuda` option is unused and is not set. Pressure uses CG with GAMG; velocity uses BiCG with Jacobi. End time stays 20.

Every GPU solve records `nvidia-smi` before the run, polls utilization and compute apps, and writes `gpu_verification.json`. The poll interval is `VCFD_GPU_POLL_INTERVAL` (default 0.2 seconds) so a 3–10 second solve still records `compute_pids` and `peak_vram_mib`. The Mac CPU baseline stored in that file is 126 iterations and centerline `1.97272 m/s`. The smoke case stops at time 20, so it is not expected to reach 126 iterations. The baseline is a reference.

The image links OpenFOAM with Ubuntu `libopenmpi-dev` (`WM_MPLIB=SYSTEMOPENMPI`). That MPI is not CUDA-aware. PETSc then aborts with error 76 unless it is started with `-use_gpu_aware_mpi 0`. `verify-gpu-solve.sh` passes `PETSC_OPTIONS` on `docker run` (default `-use_gpu_aware_mpi 0`, overridable). The image bashrc exports the same default for later builds. `run-worker.sh` does not start the solver itself; it calls `verify-gpu-solve.sh`.

Uploaded next to `status.json`:

```text
gpu_verification.json
nvidia-smi-during-solve.csv
nvidia-smi-apps.csv
nvidia-smi-before.txt
log.<solver>
nvidia-smi.txt
worker.log
results.tar.gz
```

## Watchdog

`user-data.sh` starts a background sleep of `VCFD_GPU_MAX_RUNTIME_SEC` (expected hours times 3600, at least 60 seconds, at most 86400). When that fires it signals the main shell so the EXIT trap calls `terminate-instances` on the instance id from instance metadata. That id is the ephemeral `Role=gpu-worker` instance. It is not `i-0747d14f4bef95206`. `run-worker.sh` also wraps the solve in `timeout` for the same limit. A hung solve still ends the instance when the role allows `ec2:TerminateInstances` on `Role=gpu-worker`.

## Same check on the existing GPU host

Do not launch a second instance to try the container. On `openfoam-gpu` (`i-0747d14f4bef95206`, Elastic IP `44.206.48.112`):

```bash
ssh -i ~/.ssh/openfoam-gpu.pem ubuntu@44.206.48.112
./scripts/verify-gpu-solve.sh --dry-run \
  --case cases/projects/laminar-pipe-flow-case2-3d-gpu \
  --image vcfd-openfoam-cuda:v2506
./scripts/verify-gpu-solve.sh \
  --case cases/projects/laminar-pipe-flow-case2-3d-gpu \
  --image vcfd-openfoam-cuda:v2506
```

The script copies the case to a temporary directory before it swaps in the `.gpu` dictionaries. The git checkout stays on the CPU dictionaries. Docker is `docker run --rm --gpus all`. Native OpenFOAM 14 on that host stays `VCFD_OPENFOAM_RUNTIME=cpu`. Project sync, if you need the case on the host, is [aws-sync.md](aws-sync.md).

## Stage a case

Adapt first, then stage. Staging does not launch an instance.

```bash
uv run python scripts/adapt_case.py tandem30 --config cases/adapt/tandem_30ms.json
```

```text
stage_gpu_run(case_name="tandem30", project="demo", client="acme", expected_hours=1)
get_gpu_run_status(run_id="...")
```

Or from the shell, in one confirm step, after `VCFD_S3_BUCKET` is set:

```bash
./deploy/aws/gpu/launch-gpu.sh --dry-run
./deploy/aws/gpu/launch-gpu.sh \
  --adapt-config cases/adapt/tandem_30ms.json \
  --case-name tandem30 \
  --bucket "$VCFD_S3_BUCKET" \
  --confirm
```

That adapt config is the tandem demo: [demos/tandem-adapted/README.md](demos/tandem-adapted/README.md). Service scope and the fee sketch are in [service-offerings.md](service-offerings.md).

S3 layout, separate from `paraview/`:

```text
s3://BUCKET/projects/<project>/clients/<client>/cases/<case>/runs/<run_id>/
  manifest.json
  case.tar.gz
  status.json
  worker.log
  results.tar.gz
  gpu_verification.json
  nvidia-smi-during-solve.csv
  nvidia-smi-apps.csv
  log.<solver>
```

`project` and `client` default to `default`.

## Status and cleanup

```bash
./deploy/aws/gpu/status-gpu.sh
./deploy/aws/gpu/teardown-gpu.sh --confirm
```

`teardown-gpu.sh` terminates an instance only when its `Role` tag is `gpu-worker`. It will not terminate the voice host. Pass `--confirm`.

A worker terminates itself at the end of user-data when its instance role allows `ec2:TerminateInstances` on `Role=gpu-worker`. If that call fails, the instance keeps running and the status script still works. Run teardown so the hourly charge stops.

Example role policy. Replace the bucket name. Do not attach this to the voice host.

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": ["s3:GetObject", "s3:PutObject", "s3:ListBucket"],
      "Resource": [
        "arn:aws:s3:::YOUR_BUCKET",
        "arn:aws:s3:::YOUR_BUCKET/projects/*"
      ]
    },
    {
      "Effect": "Allow",
      "Action": "ec2:TerminateInstances",
      "Resource": "*",
      "Condition": {"StringEquals": {"aws:ResourceTag/Role": "gpu-worker"}}
    }
  ]
}
```

Pass the profile with `--instance-profile`. The launch script does not create IAM roles.

## Longer runs and restart

`stage_gpu_run(..., checkpoint=true)` packs a copy of the case with `purgeWrite 0`. The case in the workspace is left as it was. If that copy already has a time directory other than `0/`, `startFrom` becomes `latestTime`.

The worker uploads `results.tar.gz` after a success and after a solver failure. Continue a run with:

```bash
./deploy/aws/gpu/launch-gpu.sh --s3-uri s3://BUCKET/projects/.../runs/RUN_ID --restart --confirm
```

`--restart` downloads `results.tar.gz` when it exists, copies the `.gpu` dictionaries when a GPU image is set, sets `purgeWrite 0` and `startFrom latestTime`, and runs the solver only. A fresh run always executes `blockMesh && checkMesh` and then the solver.

For a multi-hour window, pass `expected_hours` so the spoken estimate matches the budget. Above 8 hours the tool adds a warning. The voice host job timeout does not apply to this worker. `VCFD_GPU_MAX_RUNTIME_SEC` stops the instance if the solve hangs. A normal solve still ends at the case `endTime`.

## Mesh failure

`validate_setup` checks dictionaries and Curle points before a local solve. A fresh worker run always executes `blockMesh` and `checkMesh`.

- `blockMesh` errors about a face or vertex: the case archive does not match the template topology. Stage again from `create_adapted_case` or `scripts/adapt_case.py`. Do not hand-edit the worker.
- `checkMesh` fails non-orthogonality or skewness: stay on `mesh_density=coarse`. The reference tandem mesh is 1248 cells and the side-mirror mesh is 568. Fine doubles the in-plane counts.
- Observers inside the mesh: `validate_setup` reports that before you stage. Move `observer_distance_diameters` out past the far field. The reference domains extend about 8 diameters.

Read `worker.log` and `status.json` under the run prefix. Then `teardown-gpu.sh --confirm` if the instance is still up.

## Divergence

Residuals that climb, or a time step that will not finish, are a case problem.

- Keep Reynolds number at 150 unless you mean to change viscosity. `create_adapted_case` does that when `reynolds_number` is omitted. Above 300 the laminar templates warn.
- Shorten `delta_t` with `create_adapted_case` and stage again. The demo uses 0.005 s and `endTime` 0.2 s.
- A restart from a blown-up time directory will continue the bad step. Stage a fresh case, or delete the late time directories from a downloaded archive before `--restart`.

## Out of memory

The default `g6.xlarge` has 16 GiB of RAM and one L4. The coarse aeroacoustic meshes fit. A fine mesh, a longer write interval with `purgeWrite 0`, or several time directories in the archive can exhaust RAM.

- Stay on `mesh_density=coarse` for a demo.
- Use `g6.2xlarge` or `g5.2xlarge` (32 GiB) when the log shows an allocation failure or the kernel OOM killer.
- Do not pick a larger family from the command line. The allow-list is `g6.xlarge`, `g6.2xlarge`, `g5.xlarge`, and `g5.2xlarge`.

While `VCFD_OPENFOAM_GPU_IMAGE` is empty the solver does not start, so GPU memory is not in use. After a CUDA solve, `gpu_verification.json` records peak VRAM. An out-of-memory line from the process itself is still host RAM unless the log names the GPU.

## Instance left running

```bash
./deploy/aws/gpu/status-gpu.sh
./deploy/aws/gpu/teardown-gpu.sh --confirm
```

If the state file is gone, pass `--instance-id` of an instance whose `Role` tag is `gpu-worker`. The script still refuses any other role. Do not terminate `ami-0e0b252141e2c2dbf` or the voice host from this script.

SSH is limited to the `/32` used at launch. Port 8000 is not opened. The worker does not run the MCP server.
