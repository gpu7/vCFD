# Local Mac baseline

Voice-driven CFD on an Apple Silicon Mac uses Docker OpenFOAM and the MCP tools already in this repo. The voice AMI stays a later, separate host.

## Runtime

Docker Desktop with `opencfd/openfoam-default:2506` and `VCFD_OPENFOAM_MODE=docker`. On this Mac the image is `linux/arm64`. Mock mode remains the default for `uv run pytest`. A native Homebrew or source build is not the development path: the runner, `scripts/e2e_docker.sh`, and the voice AMI all call that image.

Pull once if the image is missing:

```bash
docker pull opencfd/openfoam-default:2506
```

Hagen–Poiseuille end to end (mesh, `simpleFoam`, analytical compare, ParaView zip):

```bash
./scripts/e2e_docker.sh
./scripts/regression_pipe.sh
```

`regression_pipe.sh` uses the official `full_test` geometry and exits non-zero when the velocity or pressure-drop error exceeds [validation/hagen_poiseuille.md](validation/hagen_poiseuille.md).

Grok Build on this machine already attaches over stdio. Set `VCFD_OPENFOAM_MODE=docker` in that server's env. See `./scripts/dev_stdio.sh` for the offline mock default.

## Tools and the pipe case

The speakable tools are listed in [mcp-tools.md](mcp-tools.md). The voice prompt in `prompts/voice_agent_system.md` uses `create_case`, `set_pipe_parameters`, `generate_mesh`, `check_mesh`, `start_solver`, `get_job_status`, `summarize_results`, `compare_to_analytical`, and `export_for_paraview`. `delete_case` and `clean_case` require `confirm=true`.

The pipe template is `cases/templates/hagen_poiseuille` (`simpleFoam`, axisymmetric wedge). Agent rules and the sandbox profile are `AGENTS.md`, `.grok/config.toml`, and `.grok/sandbox.toml`.

## Connect console.x.ai to this Mac

Voice Agent Builder calls remote HTTPS MCP. It does not attach to stdio. Keep the solver on this machine and publish only localhost:

1. In the shell that will run the server, export a long random `VCFD_AUTH_TOKEN`. Do not commit it and do not write it into the repo.
2. Start the listener:

   ```bash
   ./scripts/dev_http_local.sh
   ```

   That binds `127.0.0.1:8000`, Docker OpenFOAM, CPU runtime. An empty token is localhost-only. The script refuses `0.0.0.0` without a token and does not print the token.
3. Open an HTTPS tunnel you control to `127.0.0.1:8000`. For ngrok, export the same `VCFD_AUTH_TOKEN` and run `./scripts/tunnel.sh start`. Stop it with `./scripts/tunnel.sh stop` when you are not testing. Details, including a reserved domain and the free-tier URL: [tunnel.md](tunnel.md). Do not tunnel a process that started without `VCFD_AUTH_TOKEN`.
4. In the existing Voice Agent Builder agent, set Remote MCP:
   - Server URL: `https://<tunnel-host>/mcp`
   - Server label: `vcfd`
   - Authorization: `Bearer <VCFD_AUTH_TOKEN>`
5. System prompt: paste `prompts/voice_agent_system.md`.
6. First spoken case: Hagen–Poiseuille (`create_case` template `hagen_poiseuille`, then `set_pipe_parameters`, mesh, solve, `compare_to_analytical`).

This path does not run `deploy/aws/launch-ec2.sh`. The EC2 and voice-AMI path stays in [prompts/voice_agent_builder.md](../prompts/voice_agent_builder.md).

## Later: Nvidia GPU

Leave the voice AMI `ami-0e0b252141e2c2dbf` on CPU `opencfd/openfoam-default:2506`. Do not set `VCFD_OPENFOAM_RUNTIME=gpu` on that AMI or on this Mac.

A GPU solve is a separate x86_64 worker, default `g6.xlarge`. From the voice agent, `stage_gpu_run` prices and uploads a case. It does not start an instance. The operator starts it with `./deploy/aws/gpu/launch-gpu.sh --confirm`.

What is still required before that worker runs OpenFOAM: a CUDA-capable image in `VCFD_OPENFOAM_GPU_IMAGE` that can execute `simpleFoam` or `pimpleFoam` (an official GPU OpenFOAM image, or another image you choose). Until that variable is set, the worker probes the driver with `nvidia-smi` and stops. Details: [gpu-runbook.md](gpu-runbook.md).
