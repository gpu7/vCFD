#!/usr/bin/env bash
# Real Docker OpenFOAM Hagen–Poiseuille regression.
# Exits non-zero when centerline or pressure-drop error exceeds
# tests/validation_data.json. Mock pytest does not run this script.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

export VCFD_OPENFOAM_MODE=docker
export VCFD_OPENFOAM_DOCKER_IMAGE="${VCFD_OPENFOAM_DOCKER_IMAGE:-opencfd/openfoam-default:2506}"
export VCFD_CASES_ROOT="$ROOT/cases/workspace"
export VCFD_TEMPLATES_ROOT="$ROOT/cases/templates"
export VCFD_JOBS_ROOT="$ROOT/.vcfd/jobs"
export VCFD_VALIDATION_RECORD="$ROOT/tests/validation_data.json"
export VCFD_REGRESSION_CASE="regression_pipe_$$"

if ! command -v docker >/dev/null 2>&1; then
  echo "FAIL ${VCFD_REGRESSION_CASE}: docker is not on PATH"
  exit 1
fi

if ! docker image inspect "$VCFD_OPENFOAM_DOCKER_IMAGE" >/dev/null 2>&1; then
  echo "Pulling $VCFD_OPENFOAM_DOCKER_IMAGE ..."
  docker pull "$VCFD_OPENFOAM_DOCKER_IMAGE"
fi

uv run python - <<'PY'
import json
import os
import time
from pathlib import Path

from vcfd.analytics.poiseuille import validation_gate_failures
from vcfd.config import OpenFOAMMode, Settings
from vcfd.mcp_server import server as srv

record = json.loads(Path(os.environ["VCFD_VALIDATION_RECORD"]).read_text())
geom = record["geometry"]
flow = record["flow"]
mesh = record["mesh"]
tolerances = record["tolerances"]
name = os.environ["VCFD_REGRESSION_CASE"]

settings = Settings(
    cases_root=Path(os.environ["VCFD_CASES_ROOT"]),
    templates_root=Path(os.environ["VCFD_TEMPLATES_ROOT"]),
    jobs_root=Path(os.environ["VCFD_JOBS_ROOT"]),
    openfoam_mode=OpenFOAMMode.DOCKER,
    openfoam_docker_image=os.environ["VCFD_OPENFOAM_DOCKER_IMAGE"],
    max_concurrent_jobs=2,
    default_job_timeout_sec=1800,
)
srv._init(settings)
case_dir = settings.cases_root / name


def fail(step: str, detail: object) -> None:
    print(f"FAIL {name}: {step}")
    print(detail)
    print(f"  case {case_dir}")
    raise SystemExit(1)


def require(step: str, result: dict) -> dict:
    if not result.get("success"):
        fail(step, result.get("summary", result))
    return result


require("create_case", srv.create_case(name=name, template="hagen_poiseuille", classification="public_demo"))
require(
    "set_pipe_parameters",
    srv.set_pipe_parameters(
        case_name=name,
        radius=float(geom["radius_m"]),
        length=float(geom["length_m"]),
        viscosity=float(flow["viscosity_pa_s"]),
        density=float(flow["density_kg_m3"]),
        bulk_velocity=float(flow["bulk_velocity_m_s"]),
        n_axial=int(mesh["n_axial"]),
        n_radial=int(mesh["n_radial"]),
        wedge_half_angle_deg=float(geom["wedge_half_angle_deg"]),
    ),
)
require("generate_mesh", srv.generate_mesh(case_name=name))
require("check_mesh", srv.check_mesh(case_name=name))
started = require(
    "start_solver",
    srv.start_solver(case_name=name, timeout_sec=1800),
)
job_id = started["job_id"]
state = "queued"
status = None
for _ in range(600):
    status = srv.get_job_status(job_id=job_id)
    state = status["data"]["state"]
    if state in {"finished", "failed", "stopped"}:
        break
    time.sleep(2)
else:
    fail("solver", f"still {state} after 20 minutes")

if state != "finished":
    fail("solver", status.get("summary", state) if status else state)

compared = require("compare_to_analytical", srv.compare_to_analytical(case_name=name))
data = compared["data"]
print(compared["summary"])
reasons = validation_gate_failures(
    u_max_rel_error=data["u_max_rel_error"],
    delta_p_rel_error=data["delta_p_rel_error"],
    tolerances=tolerances,
    validating=bool(data["validating"]),
)
u_pct = 100.0 * float(data["u_max_rel_error"])
dp_pct = 100.0 * float(data["delta_p_rel_error"])
profile_pct = 100.0 * float(data["max_rel_error"])
u_limit = 100.0 * float(tolerances["centerline_velocity_rel_error_max"])
dp_limit = 100.0 * float(tolerances["pressure_drop_rel_error_max"])
label = "PASS" if not reasons else "FAIL"
print(f"{label} Hagen–Poiseuille regression {name}")
print(f"  Reynolds number {float(data['re']):.1f}")
print(f"  centerline velocity error {u_pct:.3f}% (limit {u_limit:.3g}%)")
print(f"  pressure-drop error {dp_pct:.3f}% (limit {dp_limit:.3g}%)")
print(f"  max profile error {profile_pct:.3f}% (recorded, not a gate)")
print(f"  case {case_dir}")
for reason in reasons:
    print(f"  {reason}")
if reasons:
    raise SystemExit(1)
PY
