#!/usr/bin/env bash
# Local Docker CPU run of cylinder_aeroacoustic. No AWS and no GPU.
# Stock voice line: "Run the short cylinder aeroacoustic demo."
# Adapted voice line: "Create a cylinder case with observers at 20 diameters
# and a freestream of 2 meters per second."
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [[ "${VCFD_OPENFOAM_RUNTIME:-cpu}" == "gpu" ]]; then
  echo "This cylinder check stays on CPU. Do not set VCFD_OPENFOAM_RUNTIME=gpu." >&2
  exit 1
fi

export VCFD_OPENFOAM_MODE=docker
export VCFD_OPENFOAM_RUNTIME=cpu
export VCFD_OPENFOAM_DOCKER_IMAGE="${VCFD_OPENFOAM_DOCKER_IMAGE:-opencfd/openfoam-default:2506}"
export VCFD_CASES_ROOT="$ROOT/cases/workspace"
export VCFD_TEMPLATES_ROOT="$ROOT/cases/templates"
export VCFD_JOBS_ROOT="$ROOT/.vcfd/jobs"

if ! command -v docker >/dev/null 2>&1; then
  echo "docker is not on PATH." >&2
  exit 1
fi

if ! docker image inspect "$VCFD_OPENFOAM_DOCKER_IMAGE" >/dev/null 2>&1; then
  echo "Pulling $VCFD_OPENFOAM_DOCKER_IMAGE ..."
  docker pull "$VCFD_OPENFOAM_DOCKER_IMAGE"
fi

NAME="e2e_cyl_$$"
uv run python - <<PY
import time
from pathlib import Path

from vcfd.config import OpenFOAMMode, OpenFOAMRuntime, Settings
from vcfd.mcp_server import server as srv

settings = Settings(
    cases_root=Path("$VCFD_CASES_ROOT"),
    templates_root=Path("$VCFD_TEMPLATES_ROOT"),
    jobs_root=Path("$VCFD_JOBS_ROOT"),
    openfoam_mode=OpenFOAMMode.DOCKER,
    openfoam_runtime=OpenFOAMRuntime.CPU,
    openfoam_docker_image="$VCFD_OPENFOAM_DOCKER_IMAGE",
    max_concurrent_jobs=2,
    default_job_timeout_sec=900,
)
srv._init(settings)
name = "$NAME"


def require(step: str, result: dict) -> dict:
    if not result.get("success"):
        print(f"FAIL {name}: {step}")
        print(result.get("summary", result))
        raise SystemExit(1)
    print(result.get("summary", step))
    return result


require(
    "create_adapted_case",
    srv.create_adapted_case(
        name=name,
        template="cylinder_aeroacoustic",
        freestream_velocity=2.0,
        observer_distance_diameters=20.0,
        classification="public_demo",
    ),
)
require("validate_setup", srv.validate_setup(case_name=name))
require("generate_mesh", srv.generate_mesh(case_name=name))
require("check_mesh", srv.check_mesh(case_name=name))
started = require("start_solver", srv.start_solver(case_name=name))
job_id = started["job_id"]
print(f"job_id {job_id}")
state = "queued"
status = None
for _ in range(300):
    status = srv.get_job_status(job_id=job_id)
    state = status["data"]["state"]
    if state in {"finished", "failed", "stopped"}:
        break
    time.sleep(2)
else:
    print(f"FAIL {name}: solver still {state}")
    raise SystemExit(1)
if state != "finished":
    print(f"FAIL {name}: solver {state}")
    print(status.get("summary", status) if status else state)
    raise SystemExit(1)

summary = require("summarize_results", srv.summarize_results(case_name=name))
curle = (summary.get("data") or {}).get("curle") or []
if not curle or "Curle" not in summary.get("summary", ""):
    print(f"FAIL {name}: summarize_results has no Curle observers")
    print(summary.get("summary", summary))
    raise SystemExit(1)
print("E2E_CYLINDER_OK", name)
PY
