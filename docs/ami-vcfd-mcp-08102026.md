# AMI inspection: vcfd-mcp-08102026

Inspected 2026-10-12. Temporary instance `i-015d0e00f40522f2d` (`c7g.large`, us-east-1) was terminated the same day. Its security group was SSH-only and has been deleted. No solver was run and `/mcp` was not called.

The voice agent AMI is `ami-0e0b252141e2c2dbf` (private, this account, created 2026-08-10, description `github vCFD v.1.2.0`). `deploy/aws/launch-ec2.sh` does not use it. That script always launches the latest Canonical Ubuntu 24.04 AMI and runs `user-data.sh`, which writes a new bearer token.

## Host

- OS: Ubuntu 24.04.4 LTS
- Kernel / arch: `7.0.0-1010-aws` aarch64
- Disk: 80 GB gp3 root, ext4, about 6.4 GB used. EFI and `/boot` partitions present. UEFI.
- Docker: Engine 29.7.2 (linux/arm64), Compose v5.4.0. `docker` enabled and active. Host package `caddy` is not installed. Caddy is the `caddy:2-alpine` image, which matches compose.
- Host Python: 3.12.3

## OpenFOAM

- Host binaries: none. No `blockMesh`, `simpleFoam`, or `foamToVTK` on `PATH`. No `/usr/lib/openfoam` or `/opt/openfoam`.
- Image `opencfd/openfoam-default:2506`: present, arm64, id `1578f5ded8bc`, 1.89 GB, created 2025-06-27.
- How the repo invokes it: `FoamRunner` runs `docker run --rm -v <cases-parent>:/work opencfd/openfoam-default:2506 bash -lc` with the OpenFOAM bashrc sourced and the case as `/work/<name>`. The MCP container holds the host Docker socket. OpenFOAM is not inside `vcfd-mcp:local`.

## vCFD layout

- `/opt/vcfd` git HEAD: `d525af4` (`Add Mac S3 watcher and launchd install for hands-off ParaView`), remote `https://github.com/gpu7/vCFD.git`, branch `master`.
- `origin/master` at inspection time: `66c0563`. Commits not in the AMI are documentation only (`91741ad` support section, `66c0563` Grok security posture). No solver or MCP code change.
- Working tree is dirty: `deploy/aws/caddy/Caddyfile` is 9 lines versus 20 in that commit. The working file is still the `:80` site proxying to `vcfd-mcp:8000`. Compose bind-mounts this working file.
- Templates on disk: `cases/templates/hagen_poiseuille` only.
- `vcfd-mcp:local`: id `899bea672381`, 582 MB, created 2026-08-10T20:12:10Z. Command is `vcfd serve --transport http --host 0.0.0.0 --port 8000`. The same Hagen–Poiseuille template is at `/app/cases/templates` inside the image.
- `/data/vcfd/cases` and `/data/vcfd/jobs` exist.
- `/etc/vcfd/vcfd.env` is mode `600`, owner root. Key names match `user-data.sh` plus the S3 keys. The S3 bucket, prefix, and region keys are duplicated in the file. Values were not recorded.
- Compose project `aws`, working dir `/opt/vcfd/deploy/aws`. Containers `aws-vcfd-mcp-1` and `aws-caddy-1` exist, restart policy `unless-stopped`, status `exited` (0) since the image was baked. They did not start on this boot. Docker does not restart a container that was stopped when the snapshot was taken.
- systemd unit `vcfd-mcp.service`: not installed. The live path is compose, as the README says.
- Listeners on the inspect host: sshd on port 22 only. UFW on the AMI allows 22, 80, and 443 from anywhere. The inspect security group did not.

## NVIDIA / CUDA

- No `nvidia-*` or `cuda*` packages.
- No `/usr/local/cuda`.
- `nvidia-smi` is not installed.
- The inspect instance was `c7g.large` (no GPU). The package check is enough: this AMI is not a CUDA image.

## Gap vs deploy scripts

| Expectation | AMI | Gap |
| --- | --- | --- |
| Ubuntu 24.04 arm64 | 24.04.4 aarch64 | None |
| Docker Engine and Compose | 29.7.2 and v5.4.0 | None |
| OpenFOAM not installed on the host | Confirmed | None |
| `opencfd/openfoam-default:2506` present | Present, arm64 | None |
| `/opt/vcfd` on `master` | `d525af4` | Docs-only commits through `66c0563` are absent. MCP image predates those commits. |
| Template `hagen_poiseuille` | On disk and in `vcfd-mcp:local` | None |
| `/data/vcfd/cases` and `/data/vcfd/jobs` | Present | None |
| `/etc/vcfd/vcfd.env` mode 600 and `user-data.sh` keys | Mode 600. Keys present. S3 keys repeated. | Duplicate S3 keys. Values not compared. |
| Compose services `vcfd-mcp` and `caddy` | Images and stopped containers exist | They stay stopped until `docker compose up -d` or `docker start`. |
| systemd `vcfd-mcp.service` not the live path | Unit not installed | None |
| No NVIDIA/CUDA | Confirmed | None |
| `launch-ec2.sh` builds this host | Script ignores this AMI | Voice launches and script launches are different machines. |

## Recommendation

Keep `ami-0e0b252141e2c2dbf` as the voice-agent image. Do not deregister it and do not replace it with a Canonical host from `launch-ec2.sh`.

The AMI already has Docker, the OpenFOAM image, the MCP image, the pipe template, case directories, and the env file the compose stack expects. The git checkout is behind `master` only by documentation. Rebaking now would not change solver behavior.

AMIs cannot be edited in place. A later refresh should derive a new AMI from this one:

1. Launch a copy with no `user-data.sh` (that script rotates `VCFD_AUTH_TOKEN` and rewrites Caddy).
2. `git pull` on `/opt/vcfd`, rebuild `vcfd-mcp:local`, then `docker compose -f deploy/aws/docker-compose.prod.yml up -d` from `/opt/vcfd`.
3. Prove `/mcp` with the existing bearer token.
4. Register a new AMI and point the voice agent at the new id.
5. Leave `ami-0e0b252141e2c2dbf` registered until that check passes.

Stay on Graviton CPU. The solver image is not a CUDA build, and this AMI has no NVIDIA packages.

Not done in this change: no new AMI, no token rotation, no Elastic IP move, no change to `vcfd-mcp-sg`, no `git pull` on the image.
