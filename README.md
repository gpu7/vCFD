# vCFD

**Voice-driven CFD:** [Grok Voice](https://x.ai/api/voice) + [MCP](https://modelcontextprotocol.io/) + [OpenFOAM](https://gitlab.com/openfoam/core/openfoam) + [ParaView](https://www.paraview.org/).

Speak natural language commands; a Grok voice agent calls vCFD MCP tools that set up and run OpenFOAM cases, then summarize results and export data for ParaView on your Mac.

> **JARVIS for CFD (pragmatic edition):** full-duplex speech → tool calls → async solvers → spoken engineering summaries. Not movie magic—solid async job handling and careful tool design.

## Architecture

```
Human (speech)
    ↕ Speech-to-Speech
Grok Voice / Voice Agent Builder
    ↓ Remote MCP (HTTP/SSE + auth)
vCFD MCP Server (Python / FastMCP)
    ↓ subprocess or Docker
OpenFOAM cases & solvers
    ↓ foamToVTK / case zip
ParaView (Mac)
```

vCFD **does not modify OpenFOAM**. It launches OpenFOAM executables and edits case dictionaries. OpenFOAM remains a separate GPLv3 runtime (see [NOTICE](NOTICE)).

The end-to-end round-trip from geometry through mesh, solve, and ParaView review is [docs/workflow/round-trip-workflow.md](docs/workflow/round-trip-workflow.md).

## Quick start (Mac Silicon)

### Requirements

- Python 3.12+ and [uv](https://github.com/astral-sh/uv)
- Optional: Docker (for real OpenFOAM; mock mode works offline)
- Optional: FreeCAD (`FreeCADCmd`) for `generate_cad_geometry` in docker/native mode
- Optional: Gmsh for `generate_mesh(..., mesher="gmsh")` in docker/native mode
- Optional: ParaView (visualization)
- [Grok Build](https://x.ai) for agentic development / local MCP

### Install

```bash
git clone https://github.com/gpu7/vCFD.git
cd vCFD
uv sync
```

### Run tests (mock OpenFOAM)

```bash
uv run pytest -q
```

### Run MCP server (stdio)

```bash
export VCFD_OPENFOAM_MODE=mock   # or docker | native
./scripts/dev_stdio.sh
```

### Attach to Grok Build

```bash
grok mcp add vcfd -- uv run --directory /path/to/vCFD vcfd-mcp
```

Or configure in `~/.grok/config.toml`:

```toml
[mcp_servers.vcfd]
command = "uv"
args = ["run", "--directory", "/path/to/vCFD", "vcfd-mcp"]
env = { VCFD_OPENFOAM_MODE = "mock" }
enabled = true
```

For a real solve on this Mac, set that env to `docker` and use image `opencfd/openfoam-default:2506`. To point the xAI voice console at this machine (HTTPS tunnel to localhost, no EC2), run `./scripts/dev_http_local.sh` and follow [docs/local-mac-baseline.md](docs/local-mac-baseline.md). On this Mac, the preferred ngrok launch is `./scripts/start-ngrok.sh`. `./scripts/tunnel.sh` opens ngrok only when `VCFD_AUTH_TOKEN` is set. See [docs/tunnel.md](docs/tunnel.md).

### First case: Hagen–Poiseuille pipe

Through MCP tools (or voice):

1. `create_case(name="pipe1", template="hagen_poiseuille")`
2. `set_pipe_parameters(case_name="pipe1", radius=0.05, bulk_velocity=0.1)`
3. `generate_mesh(case_name="pipe1")` → `check_mesh(...)`
4. `start_solver(case_name="pipe1")` → `get_job_status(job_id=...)`
5. `summarize_results` / `compare_to_analytical`
6. `build_run_artifacts(case_name="pipe1")` → `analysis/` CSVs, JSON, and SVG charts
7. `export_for_paraview` → open zip/VTK in ParaView
8. `paraview_capture(case_dir="pipe1", preset="deliverables")` → `renders/` PNG bundle
9. `archive_case_results(case_dir="pipe1", project_name="...", deliverables=True)` → compact results plus `REPORT.pdf` and `HANDOFF.md`
10. `./scripts/package_client_case.sh cases/workspace/pipe1` → client `.tar.zst` / `.tar.gz` archive

The 6-item Standard Deliverables automation pipeline is documented in [docs/workflow/round-trip-workflow.md](docs/workflow/round-trip-workflow.md).

`compare_to_analytical` reads the latest solved `U` and `p`. It fails when either field is missing or unreadable, and it does not fill in the analytical parabola. Velocity error is a fraction of the centerline speed `2 U_bulk`. Kinematic pressure is multiplied by density and compared, in pascals, with `Δp = 32 μ L U_bulk / D²` (the same as `8 μ L Q / (π R⁴)`). In mock mode the result is marked non-validating: the mock solver writes a placeholder field. Details: [docs/mcp-tools.md](docs/mcp-tools.md).

The official coarse-mesh baseline is the voice case `full_test` (Re 100, 50 axial × 20 radial, OpenFOAM 2506): centerline velocity error 0.391% and pressure-drop error 19.5%, inside gates of 1% and 25%. Record: [docs/validation/hagen_poiseuille.md](docs/validation/hagen_poiseuille.md).

### CAD pipe geometry

`generate_cad_geometry` writes a 3-D pipe as `.FCStd`, `.step`, and named meter-scaled STLs (`inlet`, `outlet`, `walls`) under an existing case. Defaults: radius 0.5 m, length 10 m, axis `+X`. Mock mode writes placeholders and does not need FreeCAD. Use template `pipe_cad_3d`, then `generate_mesh` to run `blockMesh` → `surfaceFeatureExtract` → `snappyHexMesh -overwrite`. Pass `mesher="gmsh"` to mesh the STEP file with Gmsh (MSH v2.2) and `gmshToFoam`. Details: [docs/mcp-tools.md](docs/mcp-tools.md).

1. `create_case(name="cadpipe", template="pipe_cad_3d")`
2. `generate_cad_geometry(case_name="cadpipe")`
3. `generate_mesh(case_name="cadpipe")` → `check_mesh(...)`
4. `start_solver(case_name="cadpipe")` → `get_job_status(job_id=...)`
5. `export_for_paraview`

### Aeroacoustic cylinder

`cylinder_aeroacoustic` is a coarse 2D circular cylinder (`pimpleFoam`, Re 150, 1024 cells) with Curle observers. The default run is 0.2 s. It is not FW-H. The voice AMI stays on `opencfd/openfoam-default:2506` (no CUDA). A GPU worker is a separate machine. Details: [`docs/aeroacoustics.md`](docs/aeroacoustics.md) and [`cases/templates/cylinder_aeroacoustic/README.md`](cases/templates/cylinder_aeroacoustic/README.md). Call `describe_openfoam_runtime` before talking about the image.

### Tandem cylinders

`tandem_cylinders` is two circular cylinders in a line (`pimpleFoam`, Re 150, spacing 4 diameters, 1248 cells) with Curle observers on both walls. The default run is 0.2 s. It is not FW-H. Details: [`cases/templates/tandem_cylinders/README.md`](cases/templates/tandem_cylinders/README.md).

1. `create_case(name="tandem1", template="tandem_cylinders")`
2. `generate_mesh(case_name="tandem1")` → `check_mesh(...)`
3. `start_solver(case_name="tandem1")` → `get_job_status(job_id=...)`
4. `summarize_results`

### Side mirror

`side_mirror` is a semicircular housing on a flat plate (`pimpleFoam`, Re 150, 568 cells) with Curle observers on the mirror arc. The default run is 0.2 s. It is not FW-H. Details: [`cases/templates/side_mirror/README.md`](cases/templates/side_mirror/README.md).

1. `create_case(name="mirror1", template="side_mirror")`
2. `generate_mesh(case_name="mirror1")` → `check_mesh(...)`
3. `start_solver(case_name="mirror1")` → `get_job_status(job_id=...)`
4. `summarize_results`

### Adapted aeroacoustic cases

`create_adapted_case` writes a variation of those three templates: freestream, diameter, tandem spacing, observer distance, end time, time step, and coarse or fine mesh. When Reynolds number is omitted it stays 150 and the viscosity changes with `U * D / Re`. `validate_setup` checks the dictionaries before `start_solver`. Example: “create a tandem cylinder case with 30 m/s freestream and observers at 20 diameters.”

```text
create_adapted_case(name="tandem30", template="tandem_cylinders", freestream_velocity=30, observer_distance_diameters=20)
validate_setup(case_name="tandem30")
generate_mesh(case_name="tandem30")
check_mesh(case_name="tandem30")
start_solver(case_name="tandem30")
```

Configs: [`cases/adapt/`](cases/adapt/). Helper: `uv run python scripts/adapt_case.py`. Details: [Parameter adaptation](docs/aeroacoustics.md#parameter-adaptation).

### GPU worker

`stage_gpu_run` prices a case for a separate Nvidia instance and can upload it to S3. It does not start the instance, and the voice AMI stays on CPU. The operator launches with `./deploy/aws/gpu/launch-gpu.sh --confirm`. Default type `g6.xlarge`. `opencfd/openfoam-default:2506` has no CUDA. The CUDA image is `vcfd-openfoam-cuda:v2506` from `deploy/aws/gpu/Dockerfile.openfoam-cuda`. The worker runs the solver only when `VCFD_OPENFOAM_GPU_IMAGE` is set. Mac stays on `VCFD_OPENFOAM_RUNTIME=cpu`. Details: [docs/gpu-runbook.md](docs/gpu-runbook.md).

The guarded CPU vs CPU+GPU campaign harness for the internal-airflow case studies is [docs/campaign-benchmark.md](docs/campaign-benchmark.md). It runs on `openfoam-gpu` with `vcfd-openfoam-cuda:v2506`. Case Study #2 is the idealized branching airway in `cases/projects/branching-airway-3d`. Case Study #3 is the idealized inhaler swirl passage in `cases/projects/inhaler-passage-3d`. Unit tests stay on the mock backend.

### Demo and services

The tandem walk-through (baseline, 30 m/s adaptation, summary, and ParaView export) is [docs/demos/tandem-adapted/README.md](docs/demos/tandem-adapted/README.md). Scope and fee sketches for a rapid case, a retainer, and a workshop are in [docs/service-offerings.md](docs/service-offerings.md). Those fees are a sketch, not a quote.

## OpenFOAM modes

| Mode | Env | Use when |
|------|-----|----------|
| `mock` | `VCFD_OPENFOAM_MODE=mock` | Unit tests, no OF install. Placeholder fields; `compare_to_analytical` is non-validating |
| `docker` | `VCFD_OPENFOAM_MODE=docker` | Mac or EC2 with Docker |
| `native` | `VCFD_OPENFOAM_MODE=native` | Ubuntu with OF packages |

See `.env.example` for all settings.

## Voice agent (Grok Voice Agent Builder)

1. Deploy public MCP (EC2: `./deploy/aws/launch-ec2.sh`).
2. Follow **[`prompts/voice_agent_builder.md`](prompts/voice_agent_builder.md)** — console steps + MCP fields.
3. System prompt: [`prompts/voice_agent_system.md`](prompts/voice_agent_system.md).
4. Code / paste helpers: `voice/session.example.json`, `scripts/voice_session_snippet.py --from-latest`.

```bash
./deploy/aws/launch-ec2.sh
uv run python scripts/voice_session_snippet.py --from-latest
# Paste URL + Bearer token into Voice Agent Builder remote MCP
```

## AWS EC2

Automated launch scripts (AWS CLI on your Mac):

```bash
./deploy/aws/launch-ec2.sh --dry-run   # plan only
./deploy/aws/launch-ec2.sh             # launch Ubuntu + Docker + Caddy + MCP
./deploy/aws/status.sh
./deploy/aws/teardown.sh
```

Details: [`deploy/aws/README.md`](deploy/aws/README.md).

## Project layout

```
src/vcfd/           # MCP server, OpenFOAM runner, analytics
cases/templates/    # OpenFOAM case templates (not OF source)
cases/projects/     # Named cases kept in Git. See cases/projects/README.md
web/                # Static case-study pages. Preview: ./scripts/start-preview-web.sh
docs/demos/         # Tandem baseline and adapted-case walk-through
docs/workflow/      # End-to-end round-trip workflow (Phases 1–4)
tests/              # pytest
deploy/             # Docker, systemd, AWS notes, draft client isolation template
prompts/            # Voice agent system prompt
scripts/            # dev helpers
```

## License

- **vCFD code:** [MIT](LICENSE)
- **OpenFOAM:** GPLv3 (external dependency — not distributed as part of this repo’s source)

You may charge for applications or services built with vCFD as an external controller of OpenFOAM. Do not link or redistribute modified OpenFOAM without complying with GPLv3.

## Status

- Mock OpenFOAM pipeline: tested (`uv run pytest`)
- **Real OpenFOAM via Docker** (`opencfd/openfoam-default:2506`, arm64-capable): mesh + `simpleFoam` + ParaView export verified on Mac Silicon
- Grok Build project MCP: `.grok/config.toml` (`grok mcp list`)
- Next: Voice Agent Builder / remote HTTP MCP on EC2, richer field sampling, more templates

### Docker end-to-end

```bash
# Requires Docker Desktop running and image pull once:
docker pull opencfd/openfoam-default:2506
./scripts/e2e_docker.sh

# Same pipe as the validation record. Exits non-zero when the velocity or
# pressure-drop error exceeds tests/validation_data.json:
./scripts/regression_pipe.sh

# Coarse cylinder, Curle, Docker CPU. No AWS and no GPU:
./scripts/e2e_cylinder.sh
```

Results land under `cases/workspace/` (gitignored). Open the `.foam` or `VTK/` export in ParaView. GitHub Actions workflow `Pipe regression` runs `./scripts/regression_pipe.sh` on demand and nightly. The `CI` workflow stays mock pytest.

Public demos and client work are separated. Approved public cases are listed in [`cases/public_demos.json`](cases/public_demos.json). Client working files and the per-client mapping stay outside the repository. Client inputs, results, and deliverables use the mapped private S3 bucket through `upload_client_inputs`, `fetch_client_inputs`, and `archive_client_results`. After clone, run `./scripts/install-git-hooks.sh` so pre-commit and pre-push refuse client data. Re-run that installer after pulling hook changes. See [docs/client-data-separation.md](docs/client-data-separation.md). A draft per-client CloudFormation template is in [`deploy/aws/client/isolation.yaml`](deploy/aws/client/isolation.yaml); it is not deployed until the first client signs and the owner approves. See [docs/client-aws-isolation.md](docs/client-aws-isolation.md).

### ParaView via S3 (Mac)

After `export_for_paraview` on a server with `VCFD_S3_BUCKET` configured:

```bash
# Hands-off: watch S3 → download → open ParaView
./scripts/install_paraview_s3_watch.sh install

# Or one-shot:
./scripts/fetch_paraview_from_s3.sh --latest
```

### Grok Build MCP

Project config is already set (docker mode):

```bash
grok mcp list
# tools available after restart / new session in this directory
```

---

## Support

Dark Factory  
Richard Casey  
richardcaseyhpc@protonmail.com  
+1 970-980-5975
