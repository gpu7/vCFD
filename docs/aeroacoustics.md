# Aeroacoustics

The voice-agent AMI `ami-0e0b252141e2c2dbf` stays the MCP control plane. OpenFOAM still runs only as a Docker container started by `FoamRunner`. This page is the operator path for Curle observers on that host, and for a later Nvidia GPU host that the same MCP tools can target.

No new package and no image tag change are required for Curle. Do not replace the AMI.

## Stock image

`opencfd/openfoam-default:2506` already ships the function object `Curle` in `libfieldFunctionObjects`. vCFD writes a `functions` block in `system/controlDict`. Curle writes under the case directory `postProcessing/`. That directory is already on the existing case mount (`-v <cases-parent>:/work`). No extra volume is required for Curle.

Curle uses the surface pressure (Curle's analogy). It is not the Ffowcs Williams–Hawkings (FW-H) formulation. Stock OpenFOAM v2506 does not ship an FW-H function object. vCFD does not vendor libAcoustics or any other acoustic library.

The `noise` utility and `pointNoise` need FFTW. Whether that library is present in the official image was not checked. Treat a noise post-step as later work.

## Voice AMI and a GPU host

| | Voice AMI (keep) | GPU worker |
|--|------------------|-----------------|
| Machine | Graviton, arm64, `ami-0e0b252141e2c2dbf` | Separate x86_64 Nvidia instance. See [GPU worker](#gpu-worker) |
| Role | MCP and voice control plane | Heavy unsteady cases |
| Runtime | `VCFD_OPENFOAM_RUNTIME=cpu` (default) | `VCFD_OPENFOAM_RUNTIME=gpu` |
| Image | `opencfd/openfoam-default:2506` | `VCFD_OPENFOAM_GPU_IMAGE` (a CUDA image you choose later) |
| Devices | no `--gpus` | `VCFD_OPENFOAM_GPUS`, for example `all` |
| Platform | host arch (arm64) | `VCFD_OPENFOAM_DOCKER_PLATFORM=linux/amd64` when the image is amd64-only |

`FoamRunner` adds `--gpus` only when the runtime is `gpu` and `VCFD_OPENFOAM_GPUS` is set. A GPU runtime with an empty GPU image fails before `docker run`. The stock 2506 image has no CUDA. Do not point the voice AMI at a GPU image, and do not add `--gpus` on the default path.

`deploy/Dockerfile` is unchanged. It builds the Python MCP image, not OpenFOAM.

## Longer unsteady runs

`start_solver` accepts `timeout_sec`. The server default stays 3600 seconds (`VCFD_DEFAULT_JOB_TIMEOUT_SEC`). A requested value is clamped to 60–86400. Lengthen `endTime` and `deltaT` in the case `controlDict` when you want a real unsteady record, and pass a matching `timeout_sec`.

## Cylinder reference

Template `cases/templates/cylinder_aeroacoustic` is a 2D circular cylinder. `generate_mesh` runs `blockMesh` on a polar O-grid. snappyHexMesh is not used.

Coarse mesh, for a Mac M1 or a small EC2 CPU:

- Diameter 0.1 m, freestream 1 m/s in +x, Re_D = 150 (`nu = 6.66667e-4`), laminar.
- Far-field radius 0.75 m (7.5 D). One cell in the span, `front` and `back` are `empty`.
- 8 blocks of 45°, 16 radial × 8 tangential × 1 span = 1024 cells. Radial grading packs cells on the wall.
- Upstream outer arcs are `inlet` (`U` fixed). Downstream outer arcs are `outlet` (`inletOutlet`, pressure fixed at 0). The cylinder is `noSlip`.

Default time is the short demo: `deltaT` 0.005 s, `endTime` 0.2 s (40 steps, about two convective times). Flow fields are written every 0.05 s.

Acoustic window, commented in `system/controlDict` and not active: `endTime` 8 s (about 14 shedding periods at Strouhal 0.18), `deltaT` 0.002 s. Pass `start_solver` `timeout_sec` of at least 7200. On 1024 cells that window is a long CPU job. For a higher-resolution AWS run, edit the hex counts in `blockMeshDict` from `(16 8 1)` to `(48 24 1)` (9216 cells). The same comment says how to move the outer radius from 0.75 m to 2.0 m. Keep the voice AMI as the control plane.

Curle observers, written every time step, sit 50 D from the origin at mid-span: broadside `(0 ±5 0.005)`, downstream `(5 0 0.005)`, upstream `(-5 0 0.005)`. They are outside the CFD disk. Curle uses the cylinder pressure only. Mach number is about 0.003, so the acoustic pressure is small. OpenFOAM writes `postProcessing/curleObservers/0/observerN.dat`. `summarize_results` reads those files. `export_for_paraview` packs `postProcessing/` into the zip. `compare_to_analytical` stays the pipe check.

`hagen_poiseuille` is unchanged (`simpleFoam`, no Curle). `set_pipe_parameters` stays pipe-only.

## Demo sequence

Same tools on a Mac and on the voice AMI, after that host is running a rebuilt MCP image:

1. `create_case` name `cyl1`, template `cylinder_aeroacoustic`
2. `generate_mesh`
3. `check_mesh` (about 1024 cells)
4. `start_solver` with no extra timeout. The default end time is 0.2 s. The 3600 s job limit covers it.
5. `get_job_status` until the job is finished
6. `summarize_results` for the Curle pressures
7. `export_for_paraview`

For the commented 8 s acoustic window, edit `controlDict`, then call `start_solver` with `timeout_sec` of at least 7200. That window is not the voice demo.

Local Docker CPU check, no AWS and no GPU:

```bash
./scripts/e2e_cylinder.sh
```

That script calls `create_adapted_case` on `cylinder_aeroacoustic` with freestream 2 m/s and observers at 20 diameters, then `validate_setup`, `generate_mesh`, `check_mesh`, `start_solver`, and `summarize_results`. Reynolds number stays 150. The stock path is still `create_case` name `cyl1`, template `cylinder_aeroacoustic`, then the same mesh and solve steps.

Voice lines that exercise this template:

- “Run the short cylinder aeroacoustic demo.”
- “Create a cylinder case with observers at 20 diameters and a freestream of 2 meters per second.”

The packaged tandem walk-through (baseline, 30 m/s adaptation, summary, and ParaView zip) is [demos/tandem-adapted/README.md](demos/tandem-adapted/README.md). Service scope is [service-offerings.md](service-offerings.md).

## Parameter adaptation

`create_adapted_case` copies `cylinder_aeroacoustic`, `tandem_cylinders`, or `side_mirror` and writes a ready-to-run case. Omitted arguments keep the template values: diameter 0.1 m, freestream 1 m/s, Reynolds number 150, `endTime` 0.2 s, `deltaT` 0.005 s, observers at 50 diameters, coarse mesh. Tandem center spacing defaults to 4 diameters and must be at least 3. Spacing is accepted only for `tandem_cylinders`.

When `reynolds_number` is omitted, the Reynolds number stays 150 and the kinematic viscosity is set to `U * D / 150`. A freestream of 30 m/s at diameter 0.1 m therefore uses `nu = 0.02`. The tool summary states velocity, diameter, Reynolds number, and viscosity. Above Reynolds number 300 the summary warns that these laminar setups may not apply.

`mesh_density` `coarse` keeps the template cell counts (1024, 1248, and 568). `fine` doubles the cylinder hex counts from `(16 8 1)` to `(32 16 1)` and doubles the in-plane counts of the tandem and side-mirror meshes. The span stays 0.01 m.

A cylinder diameter change scales the polar O-grid in x and y. Tandem and side-mirror cases rebuild the same topology with lengths in units of the diameter, so the far field stays the same number of diameters. Curle observers move with the diameter and the requested distance, at mid-span `z = 0.005`. Tandem observers sit about the midpoint between the two centers. Side-mirror observers are the three fluid-side points `+y`, `+x`, and `−x`.

`validate_setup` checks the dictionaries, patch names, time controls, estimated cell count, and that every Curle observer lies outside the mesh bounding box. It does not run `checkMesh`. `start_solver` runs that check for these three templates and refuses to launch when the check reports an error. Pipe cases are unchanged. `check_mesh` remains the OpenFOAM quality check after `generate_mesh`.

Spoken request: “create a tandem cylinder case with 30 m/s freestream and observers at 20 diameters.”

```text
create_adapted_case(name="tandem30", template="tandem_cylinders", freestream_velocity=30, observer_distance_diameters=20)
validate_setup(case_name="tandem30")
generate_mesh(case_name="tandem30")
check_mesh(case_name="tandem30")
start_solver(case_name="tandem30")
get_job_status(job_id=...)
summarize_results(case_name="tandem30")
```

The shell helper writes the same case:

```bash
uv run python scripts/adapt_case.py tandem30 --config cases/adapt/tandem_30ms.json
```

A finer side-mirror mesh:

```bash
uv run python scripts/adapt_case.py mirrorFine --config cases/adapt/side_mirror_fine.json
```

```text
create_adapted_case(name="mirrorFine", template="side_mirror", mesh_density="fine")
validate_setup(case_name="mirrorFine")
generate_mesh(case_name="mirrorFine")
check_mesh(case_name="mirrorFine")
```

The JSON files in `cases/adapt/` are examples. They are not case templates. `list_templates` does not show them.

## Mac M1 and the voice AMI

| | Mac M1 | Voice AMI |
|--|--------|-----------|
| OpenFOAM | `opencfd/openfoam-default:2506` via Docker Desktop, arm64 | Same image tag, already pulled, arm64 |
| MCP | Local stdio or HTTP from the repo checkout | `vcfd-mcp:local` behind Caddy. Templates are the copy baked into that image (`VCFD_TEMPLATES_ROOT=/app/cases/templates`) |
| Cylinder demo | Works from this repo. Local Docker has meshed 1024 cells and finished the 0.2 s solve | Works after `deploy/aws/voice-ami-boot.sh` rebuilds the MCP image. The image baked on 2026-08-10 does not list this template |
| Token | Empty is fine for local stdio | The token already in `/etc/vcfd/vcfd.env`. Do not rotate it |
| Long window | Same `timeout_sec` knob | Same knob. A multi-hour job belongs on a larger CPU host chosen for that run |

A fresh instance from `ami-0e0b252141e2c2dbf` does not start MCP on its own. The snapshot left the compose containers stopped. `voice-ami-boot.sh` preserves the env file and the Caddyfile, rebuilds `vcfd-mcp:local` from `origin/master`, and runs `docker compose up -d`. Do not pass `user-data.sh` to that AMI. Do not replace the AMI. Details: [deploy/aws/README.md](../deploy/aws/README.md).

## Settings

Empty values count as unset.

| Variable | Default | Meaning |
|----------|---------|---------|
| `VCFD_OPENFOAM_RUNTIME` | `cpu` | `cpu` or `gpu` |
| `VCFD_OPENFOAM_GPU_IMAGE` | empty | Required when runtime is `gpu` |
| `VCFD_OPENFOAM_DOCKER_PLATFORM` | empty | Passed as `docker run --platform` when set |
| `VCFD_OPENFOAM_GPUS` | empty | Passed as `docker run --gpus` only on a GPU runtime |
| `VCFD_DOCKER_EXTRA_MOUNTS` | empty | Comma-separated `host:container` mounts after the case mount |

Compose interpolates those names from the shell (or a compose project `.env`) and writes them into the MCP container. An empty default keeps the voice host on CPU. Those keys override the same names in `/etc/vcfd/vcfd.env`. On a GPU host, export them before `docker compose up`.

Tool `describe_openfoam_runtime` reports the runtime, image, platform, GPU request, and extra mounts. On the voice AMI that report stays CPU. It does not describe a GPU worker.

## GPU worker

A heavy case can run on a separate x86_64 Nvidia instance. The voice AMI `ami-0e0b252141e2c2dbf` is not that instance. `stage_gpu_run` prices the case and, when `VCFD_S3_BUCKET` is set, uploads it. It does not call `RunInstances`. The operator starts the worker with `deploy/aws/gpu/launch-gpu.sh --confirm`.

| | Voice AMI (keep) | GPU worker |
|--|------------------|------------|
| Machine | Graviton, arm64, `ami-0e0b252141e2c2dbf` | x86_64, default `g6.xlarge` (1× L4, 16 GiB). Also `g6.2xlarge`, `g5.xlarge`, `g5.2xlarge` |
| Role | MCP and voice control plane | One case, then terminate |
| Runtime | `VCFD_OPENFOAM_RUNTIME=cpu` | `docker run --gpus all` on the worker only |
| Image | `opencfd/openfoam-default:2506` | `VCFD_OPENFOAM_GPU_IMAGE`. Empty stops after `nvidia-smi` |
| Ports | MCP through Caddy | SSH from the operator `/32` only. No port 8000 |

`opencfd/openfoam-default:2506` has no CUDA. No maintained CUDA image runs these `pimpleFoam` cases. The worker probes the driver with `nvidia/cuda:12.4.1-base-ubuntu22.04`. Set `VCFD_OPENFOAM_GPU_IMAGE` only when you have an image that can run the case. Do not point the voice AMI at that image, and do not add `--gpus` to the voice compose file.

Approximate Linux on-demand prices in us-east-1 as of 2026-12-04, not a bill: `g6.xlarge` $0.8048/h, `g6.2xlarge` $0.9776/h, `g5.xlarge` $1.006/h, `g5.2xlarge` $1.212/h.

Adapt, then stage:

```bash
uv run python scripts/adapt_case.py tandem30 --config cases/adapt/tandem_30ms.json
./deploy/aws/gpu/launch-gpu.sh --dry-run
./deploy/aws/gpu/launch-gpu.sh \
  --adapt-config cases/adapt/tandem_30ms.json \
  --case-name tandem30 \
  --bucket "$VCFD_S3_BUCKET" \
  --confirm
```

`stage_gpu_run` is the same staging step from the voice agent. Objects land under `s3://BUCKET/projects/<project>/clients/<client>/cases/<case>/runs/<run_id>/`, not under the `paraview/` prefix. `get_gpu_run_status` reads `status.json`.

Checkpoint and restart, mesh failure, divergence, out-of-memory, and cleanup: [gpu-runbook.md](gpu-runbook.md). Launch details: [deploy/aws/README.md](../deploy/aws/README.md).

## Verification

Offline (this repo's CI):

```bash
uv run pytest -q
uv run ruff check src tests
```

That covers the Hagen–Poiseuille mock pipeline, the circular-cylinder template, Curle file parsing, the ParaView zip, a mock `pimpleFoam` job, the timeout clamp, and the docker argv. Mock `compare_to_analytical` is marked non-validating. A live Docker solve is not part of CI.

## Operator checklist

1. Leave `ami-0e0b252141e2c2dbf` registered and leave the voice agent pointed at it.
2. Leave `VCFD_OPENFOAM_DOCKER_IMAGE=opencfd/openfoam-default:2506` and `VCFD_OPENFOAM_RUNTIME=cpu` on that host.
3. Do not run `user-data.sh` against that AMI. It rotates `VCFD_AUTH_TOKEN` and rewrites Caddy.
4. On a fresh voice-AMI instance, run `deploy/aws/voice-ami-boot.sh` once so compose is up and the MCP image contains `cylinder_aeroacoustic`. Then `create_case`, `generate_mesh`, `check_mesh`, `start_solver`. The default endTime is 0.2 s. No OpenFOAM image tag change is required.
5. Call `describe_openfoam_runtime` before claiming a GPU or a different image.
6. For a longer run, edit `endTime` / `deltaT` and pass `start_solver` `timeout_sec`.
7. For a separate GPU worker, stage with `stage_gpu_run` or `deploy/aws/gpu/launch-gpu.sh --confirm`. Keep this AMI on CPU. See [gpu-runbook.md](gpu-runbook.md).
8. FW-H and a noise/FFT post-step are later work. They are not in this template.
