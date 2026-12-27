# AWS EC2 deployment for vCFD

Scripts in this directory launch an Ubuntu 24.04 EC2 host that runs:

- **vCFD MCP** (FastMCP streamable-http on port 8000 inside Docker)
- **Caddy** reverse proxy on **80/443**
- **OpenFOAM** via Docker (`opencfd/openfoam-default:2506`) using the host Docker socket

Your AWS CLI is used from the Mac (`aws sts get-caller-identity`).

## Quick start (from the vCFD repo)

```bash
# 1) Dry-run (no instance created) — validates AMI, VPC, SG plan
./deploy/aws/launch-ec2.sh --dry-run

# 2) Launch (Graviton / arm64 by default — good cost + matches OF arm64 images)
./deploy/aws/launch-ec2.sh

# Or x86:
./deploy/aws/launch-ec2.sh --instance-type c6i.xlarge

# With a real domain for automatic HTTPS:
./deploy/aws/launch-ec2.sh --domain cfd.example.com --email you@example.com
```

Save the printed **VCFD_AUTH_TOKEN** and **public IP**. State is written to:

```
deploy/aws/out/latest.env      # instance id, IP, paths
deploy/aws/out/latest.token    # bearer token only (gitignored)
```

### Status / update / teardown

```bash
./deploy/aws/status.sh
./deploy/aws/update.sh          # git pull + rebuild on the host
./deploy/aws/teardown.sh        # terminate instance
```

### SSH when your home IP changes

`./scripts/update-aws-sg-my-ip.sh` updates TCP 22 on the openfoam-gpu security group (`sg-0941ac19f0a0f1eea`). See [docs/aws.md](../../docs/aws.md). It does not open port 8000. The voice-host group id stays in gitignored `deploy/aws/out/latest.env`.

### SSH

```bash
source deploy/aws/out/latest.env
ssh -i "$KEY_FILE" ubuntu@"$PUBLIC_IP"
sudo tail -f /var/log/vcfd-user-data.log
```

Bootstrap typically takes **10–20 minutes** (Docker + OpenFOAM image pull + first build).

## What gets created

| Resource | Name / notes |
|----------|----------------|
| EC2 instance | Tag `Name=vcfd-mcp`, Ubuntu 24.04, default VPC + public IP |
| Key pair | `vcfd-ec2` → `~/.ssh/vcfd-ec2.pem` (created if missing) |
| Security group | `vcfd-mcp-sg`: SSH from your IP `/32`, HTTP/HTTPS from `0.0.0.0/0` |
| Root volume | gp3, default 80 GB |
| On host | `/opt/vcfd` (git clone), `/data/vcfd` (cases/jobs), `/etc/vcfd/vcfd.env` |

## Architecture on the instance

```
Internet → :80/:443 Caddy → vcfd-mcp:8000 (/mcp)
                              ↓ docker.sock
                         OpenFOAM containers
                              ↓
                         /data/vcfd/cases
```

## Voice-agent AMI

The voice agent uses a private AMI, not the Canonical image that `launch-ec2.sh` selects on every run.

| | Voice AMI | `launch-ec2.sh` |
|--|-----------|-----------------|
| ID | `ami-0e0b252141e2c2dbf` (`vcfd-mcp-08102026`, arm64, baked 2026-08-10) | Latest Ubuntu 24.04 from Canonical SSM |
| Bootstrap | None. The disk already has Docker, images, and `/opt/vcfd`. | `user-data.sh` clones the repo and writes a **new** `VCFD_AUTH_TOKEN`. |

Do not point the voice agent at a host built by `launch-ec2.sh` unless you intend to rotate the bearer token and reconfigure the voice client. Do not run `user-data.sh` on a copy of `ami-0e0b252141e2c2dbf`. That script overwrites `/etc/vcfd/vcfd.env` and the Caddyfile.

A new instance from this AMI does not start the stopped compose containers, and the 2026-08-10 `vcfd-mcp:local` image does not contain `cylinder_aeroacoustic`. Run `voice-ami-boot.sh` once as root (SSH, or as user-data on a launch you start yourself). It keeps the env file and the Caddyfile, rebuilds the MCP image from `origin/master`, and runs `docker compose up -d`. It also enables `vcfd-compose.service` so a later reboot of that instance only starts compose. The unit is not on the AMI, so each new instance from the original AMI needs the script once.

```bash
# Example only. Do not pass user-data.sh here.
aws ec2 run-instances --image-id ami-0e0b252141e2c2dbf \
  --user-data file://deploy/aws/voice-ami-boot.sh ...
```

`./deploy/aws/status.sh` reads the state file from `launch-ec2.sh`. For the voice host, copy `voice-ami.env.example` outside git and pass that path. The script prints an approximate on-demand compute note. It is not a bill.

Cylinder tool order: [docs/aeroacoustics.md](../../docs/aeroacoustics.md). The voice agent speaks `prompts/voice_agent_system.md` only after that text is pasted again into Voice Agent Builder.

Inspection notes and the keep-versus-replace recommendation: [docs/ami-vcfd-mcp-08102026.md](../../docs/ami-vcfd-mcp-08102026.md).

## Per-client isolation (draft)

Each future client is meant to have a separate bucket, KMS key, IAM role, SSH security group, and `g4dn.xlarge` launch template. The draft is [`client/isolation.yaml`](client/isolation.yaml). Validate it offline with `uv run python scripts/validate_client_isolation.py`. Do not deploy it or launch instances until the first client signs and the owner approves. See [docs/client-aws-isolation.md](../../docs/client-aws-isolation.md).

## Aeroacoustics and a GPU worker

The voice AMI remains the MCP control plane on the CPU image `opencfd/openfoam-default:2506`. That image has no CUDA. Curle observers need no new package and no image tag change. FW-H is not in that image. Do not set `VCFD_OPENFOAM_RUNTIME=gpu` on this AMI, and do not add `--gpus` to the compose service.

A separate x86_64 worker is `deploy/aws/gpu/launch-gpu.sh`. Default type is `g6.xlarge` (about $0.8048/h on-demand in us-east-1 as of 2026-12-04, not a bill). Also allowed: `g6.2xlarge`, `g5.xlarge`, `g5.2xlarge`. The script resolves an Ubuntu 22.04 Deep Learning Base AMI with the Nvidia driver, or takes `--ami-id`. It refuses `ami-0e0b252141e2c2dbf`. SSH is the operator's `/32` only. The worker does not run MCP.

```bash
./deploy/aws/gpu/launch-gpu.sh --dry-run
./deploy/aws/gpu/launch-gpu.sh \
  --adapt-config cases/adapt/tandem_30ms.json \
  --case-name tandem30 \
  --bucket "$VCFD_S3_BUCKET" \
  --confirm
./deploy/aws/gpu/status-gpu.sh
./deploy/aws/gpu/teardown-gpu.sh --confirm
```

`--dry-run` calls no AWS API. `--confirm` uploads the case under `projects/<project>/clients/<client>/...` and launches. `VCFD_OPENFOAM_GPU_IMAGE` empty means the worker checks `nvidia-smi` and does not start the case solver. The pinned CUDA tag is `vcfd-openfoam-cuda:v2506`. Voice-side staging is `stage_gpu_run` / `get_gpu_run_status`.

Details: [docs/aeroacoustics.md](../../docs/aeroacoustics.md) and [docs/gpu-runbook.md](../../docs/gpu-runbook.md).

## Grok Voice remote MCP

After the stack is up:

```json
{
  "type": "mcp",
  "server_url": "http://YOUR_PUBLIC_IP/mcp",
  "server_label": "vcfd",
  "authorization": "Bearer YOUR_TOKEN"
}
```

Prefer **HTTPS** once DNS points at the instance:

```json
{
  "type": "mcp",
  "server_url": "https://YOUR_DOMAIN/mcp",
  "server_label": "vcfd",
  "authorization": "Bearer YOUR_TOKEN"
}
```

System prompt: `prompts/voice_agent_system.md`.

> **Note:** Some Voice clients require HTTPS. For IP-only demos, use a tunnel (Cloudflare Tunnel / ngrok) or attach a domain.

## Recommended instance sizes

| Use | Type | Notes |
|-----|------|--------|
| Demo / small laminar cases | `c7g.large` or `c7g.xlarge` | Arm/Graviton, lower cost |
| Heavier CFD | `c7g.2xlarge` or `c6i.2xlarge` | More cores for mesh/solve |
| x86-only images | `c6i.xlarge` | If an OF image is amd64-only |
| GPU worker | `g6.xlarge` (or `g6.2xlarge`, `g5.xlarge`, `g5.2xlarge`) | Separate x86_64 host. `deploy/aws/gpu/launch-gpu.sh`. Do not use the voice AMI. |

Default script: **`c7g.xlarge`**.

## Cost control

- Run `./deploy/aws/teardown.sh` when idle (stops compute charges).
- Or stop (not terminate) the instance in the console to keep disk.
- OpenFOAM image + cases use EBS; 80 GB gp3 is a starting point.
- Cap concurrent solvers: `VCFD_MAX_CONCURRENT_JOBS` in `/etc/vcfd/vcfd.env`.

## Security notes

- Bearer token is required for remote MCP when `VCFD_AUTH_TOKEN` is set.
- Docker socket is mounted into the MCP container so it can run OpenFOAM — treat the host as a **single-tenant CFD worker**, not a multi-tenant public PaaS.
- Tighten SG later: restrict 80/443 to your IP or put an ALB + WAF in front.
- Never commit `deploy/aws/out/` or `.pem` files (gitignored).

## Manual / existing instance

1. Launch Ubuntu 24.04 yourself.
2. Copy `user-data.sh` logic or run equivalent steps.
3. Place env at `/etc/vcfd/vcfd.env` (see `env.example`).
4. `docker compose -f deploy/aws/docker-compose.prod.yml up -d` from `/opt/vcfd`.

## Troubleshooting

| Symptom | Check |
|---------|--------|
| SSH timeout | SG SSH CIDR, instance running, public IP |
| `/mcp` connection refused | `sudo tail -100 /var/log/vcfd-user-data.log`, `docker compose ps` |
| OpenFOAM jobs fail | `docker pull opencfd/openfoam-default:2506`, socket mount |
| Auth errors from Voice | Matching `Authorization: Bearer` vs `/etc/vcfd/vcfd.env` |
| HTTPS cert fails | DNS A record, ports 80/443 open, `VCFD_DOMAIN` + email set |

## Next after EC2 is up

1. Confirm `./deploy/aws/status.sh` and hit `/mcp`.
2. Point Grok Voice Agent Builder at the MCP URL + token.
3. Voice: “Create a Hagen–Poiseuille pipe case and mesh it.”
