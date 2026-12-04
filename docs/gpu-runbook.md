# GPU worker runbook

The voice AMI `ami-0e0b252141e2c2dbf` stays the MCP control plane. GPU work runs on a separate x86_64 instance tagged `Role=gpu-worker`. Scripts live in `deploy/aws/gpu/`. They do not read the voice-host state file and they do not open port 8000.

`opencfd/openfoam-default:2506` has no CUDA. The worker runs `nvidia-smi` inside `nvidia/cuda:12.4.1-base-ubuntu22.04`. It starts `pimpleFoam` only when `VCFD_OPENFOAM_GPU_IMAGE` names an image. There is no maintained CUDA image for these Curle cases yet. An empty image stops the worker after the probe, uploads the log, and terminates the instance.

Prices in `stage_gpu_run` are approximate Linux on-demand rates for us-east-1 as of 2026-12-04. They are not a bill.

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

`--restart` downloads `results.tar.gz` when it exists, sets `purgeWrite 0` and `startFrom latestTime`, and skips `blockMesh` when `constant/polyMesh/points` is already there.

For a multi-hour window, pass `expected_hours` so the spoken estimate matches the budget. Above 8 hours the tool adds a warning. The voice host job timeout does not apply to this worker. The worker runs until the case `endTime` or until the process exits.

## Mesh failure

`validate_setup` checks dictionaries and Curle points before a local solve. The worker runs `blockMesh` and `checkMesh` when the archive has no mesh.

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

GPU memory is not the limit while `VCFD_OPENFOAM_GPU_IMAGE` is empty, because the solver does not start. An out-of-memory line during `pimpleFoam` is host RAM.

## Instance left running

```bash
./deploy/aws/gpu/status-gpu.sh
./deploy/aws/gpu/teardown-gpu.sh --confirm
```

If the state file is gone, pass `--instance-id` of an instance whose `Role` tag is `gpu-worker`. The script still refuses any other role. Do not terminate `ami-0e0b252141e2c2dbf` or the voice host from this script.

SSH is limited to the `/32` used at launch. Port 8000 is not opened. The worker does not run the MCP server.
