# Aeroacoustics

The voice-agent AMI `ami-0e0b252141e2c2dbf` stays the MCP control plane. OpenFOAM still runs only as a Docker container started by `FoamRunner`. This page is the operator path for Curle observers on that host, and for a later Nvidia GPU host that the same MCP tools can target.

No new package and no image tag change are required for Curle. Do not replace the AMI.

## Stock image

`opencfd/openfoam-default:2506` already ships the function object `Curle` in `libfieldFunctionObjects`. vCFD writes a `functions` block in `system/controlDict`. Curle writes under the case directory `postProcessing/`. That directory is already on the existing case mount (`-v <cases-parent>:/work`). No extra volume is required for Curle.

Curle uses the surface pressure (Curle's analogy). It is not the Ffowcs Williams–Hawkings (FW-H) formulation. Stock OpenFOAM v2506 does not ship an FW-H function object. vCFD does not vendor libAcoustics or any other acoustic library.

The `noise` utility and `pointNoise` need FFTW. Whether that library is present in the official image was not checked. Treat a noise post-step as later work.

## Voice AMI and a GPU host

| | Voice AMI (keep) | Future GPU host |
|--|------------------|-----------------|
| Machine | Graviton, arm64, `ami-0e0b252141e2c2dbf` | Separate Nvidia instance, x86_64 |
| Role | MCP and voice control plane | Heavy unsteady cases |
| Runtime | `VCFD_OPENFOAM_RUNTIME=cpu` (default) | `VCFD_OPENFOAM_RUNTIME=gpu` |
| Image | `opencfd/openfoam-default:2506` | `VCFD_OPENFOAM_GPU_IMAGE` (a CUDA image you choose later) |
| Devices | no `--gpus` | `VCFD_OPENFOAM_GPUS`, for example `all` |
| Platform | host arch (arm64) | `VCFD_OPENFOAM_DOCKER_PLATFORM=linux/amd64` when the image is amd64-only |

`FoamRunner` adds `--gpus` only when the runtime is `gpu` and `VCFD_OPENFOAM_GPUS` is set. A GPU runtime with an empty GPU image fails before `docker run`. The stock 2506 image has no CUDA. Do not point the voice AMI at a GPU image, and do not add `--gpus` on the default path.

`deploy/Dockerfile` is unchanged. It builds the Python MCP image, not OpenFOAM.

## Longer unsteady runs

`start_solver` accepts `timeout_sec`. The server default stays 3600 seconds (`VCFD_DEFAULT_JOB_TIMEOUT_SEC`). A requested value is clamped to 60–86400. Lengthen `endTime` and `deltaT` in the case `controlDict` when you want a real unsteady record, and pass a matching `timeout_sec`.

## Cylinder stub

Template `cases/templates/cylinder_aeroacoustic`:

- Solver `pimpleFoam`, laminar, incompressible.
- `endTime` 0.01 s and `deltaT` 0.001 s so an accidental launch stays short.
- Curle observers on patch `cylinder`, sound speed 343 m/s, one observer point.
- The mesh is a coarse channel with a square hole. It is a stand-in, not a circular cylinder, and `blockMesh` has not been run on it.

`hagen_poiseuille` is unchanged (`simpleFoam`, no Curle). `set_pipe_parameters` stays pipe-only.

The MCP image baked on the voice AMI (`vcfd-mcp:local`, 2026-08-10) does not contain this template. It ships in git and in the next image build. Rebuilding that host is a later step. Do not rebake or replace `ami-0e0b252141e2c2dbf` as part of this change.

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

Tool `describe_openfoam_runtime` reports the runtime, image, platform, GPU request, and extra mounts.

## Verification

Offline (this repo's CI):

```bash
uv run pytest -q
uv run ruff check src tests
```

That covers the Hagen–Poiseuille mock pipeline, the cylinder stub copy, a mock `pimpleFoam` job, the timeout clamp, and the docker argv (no live container). A Docker solve of the stub is not part of CI.

## Operator checklist

1. Leave `ami-0e0b252141e2c2dbf` registered and leave the voice agent pointed at it.
2. Leave `VCFD_OPENFOAM_DOCKER_IMAGE=opencfd/openfoam-default:2506` and `VCFD_OPENFOAM_RUNTIME=cpu` on that host.
3. Do not run `user-data.sh` against that AMI. It rotates `VCFD_AUTH_TOKEN` and rewrites Caddy.
4. For a Curle case on the current image, use template `cylinder_aeroacoustic` or add a `Curle` function object to an unsteady case. No image pull beyond the existing 2506 tag is required.
5. Call `describe_openfoam_runtime` before claiming a GPU or a different image.
6. For a longer run, edit `endTime` / `deltaT` and pass `start_solver` `timeout_sec`.
7. When a CUDA-capable OpenFOAM image exists, launch a separate x86_64 Nvidia host. Set `VCFD_OPENFOAM_RUNTIME=gpu`, `VCFD_OPENFOAM_GPU_IMAGE`, and `VCFD_OPENFOAM_GPUS` there. Keep the Graviton AMI as the voice control plane.
8. FW-H, a real circular cylinder, and a noise/FFT post-step are later templates. They are not in this stub.
