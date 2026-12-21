# MCP on the openfoam-gpu host

This is the long-lived EC2 instance whose Name tag is `openfoam-gpu` (`g4dn.xlarge`, Ubuntu 24.04). It is not the voice AMI and it is not a `launch-gpu.sh` worker. The MCP server listens on `127.0.0.1:8000` only. Port 8000 stays closed in the security group. SSH stays on port 22 from the operator address.

Checked on 2026-12-18. OpenFOAM is the native OpenFOAM 14 install. `nvidia-smi` sees the GPU. No OpenFOAM solver binary with a GPU name was next to `simpleFoam`, and `nvcc` is not on the default `PATH`. The server therefore uses native mode, not `VCFD_OPENFOAM_RUNTIME=gpu`. That runtime is the Docker `--gpus` path and requires `VCFD_OPENFOAM_GPU_IMAGE`.

## What is on the host

| Item | Value |
| --- | --- |
| GPU | Tesla T4, driver 580.196.07, 15360 MiB |
| OpenFOAM | 14, `/opt/openfoam14/etc/bashrc` |
| `simpleFoam` | `/opt/openfoam14/bin/simpleFoam` |
| Current solver entry | `foamRun -solver incompressibleFluid` (`simpleFoam -help` says it has been superseded) |
| MPI | `/usr/bin/mpirun` |
| CUDA toolkit | `/usr/local/cuda-13.5` (`nvcc` is in `bin/` and not on the default `PATH`) |
| Repo | `~/vCFD` at `master` `7513e00` |
| Process | pid file `~/vcfd-mcp.pid`, log `~/vcfd-mcp.log` |

## Commands that worked

From the operator machine, with the `openfoam-gpu` key. The address is the permanent Elastic IP. Allocation and how to re-associate it are in [aws.md](aws.md).

```bash
ssh -i ~/.ssh/openfoam-gpu.pem ubuntu@44.206.48.112
```

On the instance:

```bash
nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv,noheader
bash -lc 'source /opt/openfoam14/etc/bashrc && command -v simpleFoam && simpleFoam -help'
```

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"
git clone --branch master https://github.com/gpu7/vCFD.git ~/vCFD
cd ~/vCFD
uv sync
```

`~/vCFD/.env` is mode `600` and is not in git. Generate the token on the host. Do not copy a laptop `.env`. The file sets:

```text
VCFD_CASES_ROOT=/home/ubuntu/vCFD/cases/workspace
VCFD_TEMPLATES_ROOT=/home/ubuntu/vCFD/cases/templates
VCFD_PROJECTS_ROOT=/home/ubuntu/vCFD/cases/projects
VCFD_JOBS_ROOT=/home/ubuntu/vCFD/.vcfd/jobs
VCFD_OPENFOAM_MODE=native
VCFD_OPENFOAM_BASHRC=/opt/openfoam14/etc/bashrc
VCFD_OPENFOAM_RUNTIME=cpu
VCFD_HOST=127.0.0.1
VCFD_PORT=8000
VCFD_AUTO_OPEN_PARAVIEW=0
VCFD_AUTH_TOKEN=<generated on the host>
```

```bash
cd ~/vCFD
export PATH="$HOME/.local/bin:$PATH"
setsid nohup uv run vcfd serve --transport http --host 127.0.0.1 --port 8000 \
  > ~/vcfd-mcp.log 2>&1 < /dev/null &
echo $! > ~/vcfd-mcp.pid
```

A native `FoamRunner` call of `simpleFoam -help` exited 0. The HTTP server loaded 22 tools. `initialize` without the bearer token is rejected. The same call with the bearer token returns `serverInfo`. There is no systemd unit yet.
