#!/usr/bin/env bash
# Run one OpenFOAM solve in the CUDA image and write gpu_verification.json.
#
#   ./scripts/verify-gpu-solve.sh --dry-run \
#     --case cases/projects/laminar-pipe-flow-case2-3d-gpu \
#     --image vcfd-openfoam-cuda:v2506
#
# On openfoam-gpu (i-0747d14f4bef95206, 44.206.48.112), the same command
# without --dry-run uses docker run --gpus all. It copies the case first
# so the git CPU dictionaries stay in place. --in-place is for the worker,
# which already unpacked a private copy.
#
# --dry-run prints the docker command and does not run docker or nvidia-smi.
set -euo pipefail

DRY=0
IN_PLACE=0
RESTART=0
CASE=""
IMAGE="${VCFD_OPENFOAM_GPU_IMAGE:-}"
SOLVER=""
OUT=""
GPUS="${VCFD_OPENFOAM_GPUS:-all}"
MAX="${VCFD_GPU_MAX_RUNTIME_SEC:-3600}"

usage() {
  sed -n '1,20p' "$0" | sed 's/^# \{0,1\}//'
  exit 2
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run) DRY=1; shift ;;
    --in-place) IN_PLACE=1; shift ;;
    --restart) RESTART=1; shift ;;
    --case) CASE="$2"; shift 2 ;;
    --image) IMAGE="$2"; shift 2 ;;
    --solver) SOLVER="$2"; shift 2 ;;
    --out) OUT="$2"; shift 2 ;;
    --gpus) GPUS="$2"; shift 2 ;;
    -h|--help) usage ;;
    *) echo "Unknown arg: $1" >&2; usage ;;
  esac
done

if [[ -z "$CASE" || -z "$IMAGE" ]]; then
  echo "Pass --case and --image. --dry-run only prints the docker command." >&2
  exit 2
fi
if [[ ! -d "$CASE" ]]; then
  echo "Case directory not found: $CASE" >&2
  exit 1
fi
if [[ ! "$MAX" =~ ^[0-9]+$ ]]; then
  echo "VCFD_GPU_MAX_RUNTIME_SEC must be an integer number of seconds." >&2
  exit 2
fi
if [[ "$MAX" -lt 60 ]]; then
  MAX=60
fi
if [[ "$MAX" -gt 86400 ]]; then
  MAX=86400
fi
if [[ "$GPUS" == *$'\n'* || "$GPUS" == *'`'* || "$GPUS" == *'$'* ]]; then
  echo "GPU device list is not allowed." >&2
  exit 2
fi

CASE="$(cd "$CASE" && pwd)"
CASE_NAME="$(basename "$CASE")"
if [[ ! "$CASE_NAME" =~ ^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$ ]]; then
  echo "Case name is not allowed." >&2
  exit 1
fi

if [[ -z "$SOLVER" ]]; then
  if [[ ! -f "$CASE/system/controlDict" ]]; then
    echo "controlDict is missing." >&2
    exit 1
  fi
  SOLVER="$(python3 - "$CASE/system/controlDict" <<'PY'
import re
import sys
from pathlib import Path

text = Path(sys.argv[1]).read_text(encoding="utf-8", errors="replace")
found = "simpleFoam"
for line in text.splitlines():
    code = line.split("//", 1)[0]
    match = re.match(r"\s*application\s+([^;]*);", code)
    if match:
        found = match.group(1).strip()
        break
if not re.fullmatch(r"[A-Za-z][A-Za-z0-9]{0,31}", found):
    raise SystemExit(f"Solver name {found!r} is not allowed.")
print(found)
PY
)"
fi
if [[ ! "$SOLVER" =~ ^[A-Za-z][A-Za-z0-9]{0,31}$ ]]; then
  echo "Solver name is not allowed." >&2
  exit 1
fi

if [[ "$RESTART" -eq 1 ]]; then
  FOAM_CMDS="${SOLVER}"
else
  FOAM_CMDS="blockMesh && checkMesh && ${SOLVER}"
fi

# set -e after the source. OpenFOAM etc/bashrc returns non-zero when the
# optional prefs.sh is absent, and nounset is already off inside that file.
SHELL_CMD="if [ -f /openfoam/bash.rc ]; then . /openfoam/bash.rc; elif [ -f /usr/lib/openfoam/openfoam2506/etc/bashrc ]; then . /usr/lib/openfoam/openfoam2506/etc/bashrc; elif [ -f /opt/vcfd-openfoam/etc/bashrc ]; then . /opt/vcfd-openfoam/etc/bashrc; fi; set -e; cd /work/${CASE_NAME} && ${FOAM_CMDS}"
# Ubuntu SYSTEMOPENMPI is not CUDA-aware. PETSc aborts (error 76) without this.
PETSC_OPTS="${PETSC_OPTIONS:--use_gpu_aware_mpi 0}"

# Printed for --dry-run against the given case. A real run copies first.
print_docker() {
  local parent="$1"
  echo "timeout ${MAX} docker run --rm --gpus ${GPUS} -e PETSC_OPTIONS=\"${PETSC_OPTS}\" -v ${parent}:/work ${IMAGE} bash -lc '${SHELL_CMD}'"
}

if [[ "$DRY" -eq 1 ]]; then
  print_docker "$(dirname "$CASE")"
  echo "Dry run. docker was not executed. Case dictionaries were not modified."
  exit 0
fi

WORK="$CASE"
TMP=""
if [[ "$IN_PLACE" -ne 1 ]]; then
  TMP="$(mktemp -d)"
  mkdir -p "$TMP/parent"
  cp -a "$CASE" "$TMP/parent/$CASE_NAME"
  WORK="$TMP/parent/$CASE_NAME"
fi

apply_gpu_dicts() {
  local case_dir="$1"
  if [[ -f "$case_dir/system/controlDict.gpu" ]]; then
    cp "$case_dir/system/controlDict.gpu" "$case_dir/system/controlDict"
  fi
  if [[ -f "$case_dir/system/fvSolution.gpu" ]]; then
    cp "$case_dir/system/fvSolution.gpu" "$case_dir/system/fvSolution"
  fi
}
apply_gpu_dicts "$WORK"
if [[ "$RESTART" -eq 1 && -f "$WORK/system/controlDict" ]]; then
  sed -i -E 's/(purgeWrite[[:space:]]+)[0-9]+/\10/' "$WORK/system/controlDict"
  sed -i -E 's/(startFrom[[:space:]]+)[A-Za-z]+/\1latestTime/' "$WORK/system/controlDict"
fi

if [[ -z "$OUT" ]]; then
  if [[ "$IN_PLACE" -eq 1 ]]; then
    OUT="$(dirname "$WORK")"
  else
    OUT="${PWD}/vcfd-gpu-verify-${CASE_NAME}"
  fi
fi
mkdir -p "$OUT"
BEFORE="$OUT/nvidia-smi-before.txt"
UTIL="$OUT/nvidia-smi-during-solve.csv"
APPS="$OUT/nvidia-smi-apps.csv"
LOG="$OUT/log.${SOLVER}"

{
  echo "# nvidia-smi before the solve"
  nvidia-smi || true
  echo "# name, driver_version, memory.total"
  nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv,noheader || true
} >"$BEFORE" 2>&1

: >"$UTIL"
: >"$APPS"
poll_pid=""
cleanup_poll() {
  if [[ -n "${poll_pid}" ]]; then
    kill "$poll_pid" 2>/dev/null || true
    wait "$poll_pid" 2>/dev/null || true
    poll_pid=""
  fi
}
trap cleanup_poll EXIT
(
  while true; do
    nvidia-smi --query-gpu=timestamp,utilization.gpu,utilization.memory,memory.used \
      --format=csv,noheader >>"$UTIL" 2>/dev/null || true
    nvidia-smi --query-compute-apps=pid,process_name,used_memory \
      --format=csv,noheader >>"$APPS" 2>/dev/null || true
    sleep "${VCFD_GPU_POLL_INTERVAL:-0.2}"
  done
) &
poll_pid=$!

PARENT="$(dirname "$WORK")"
start_sec="$(date +%s)"
set +e
set -o pipefail
timeout "$MAX" docker run --rm --gpus "$GPUS" \
  -e "PETSC_OPTIONS=${PETSC_OPTS}" \
  -v "${PARENT}:/work" "$IMAGE" bash -lc "$SHELL_CMD" \
  2>&1 | tee "$LOG"
solve_code="${PIPESTATUS[0]}"
set +o pipefail
set -e
end_sec="$(date +%s)"
cleanup_poll
trap - EXIT
wall="$((end_sec - start_sec))"

if [[ "$LOG" != "$WORK/log.${SOLVER}" && -f "$LOG" ]]; then
  cp "$LOG" "$WORK/log.${SOLVER}" || true
fi

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
VERIFY_PY=""
if [[ -f /opt/vcfd/src/vcfd/gpu_verify.py ]]; then
  VERIFY_PY=/opt/vcfd/src/vcfd/gpu_verify.py
elif [[ -f "$REPO_ROOT/src/vcfd/gpu_verify.py" ]]; then
  VERIFY_PY="$REPO_ROOT/src/vcfd/gpu_verify.py"
fi
if [[ -n "$VERIFY_PY" ]]; then
  python3 "$VERIFY_PY" \
    --log "$LOG" \
    --util "$UTIL" \
    --apps "$APPS" \
    --before "$BEFORE" \
    --out "$OUT/gpu_verification.json" \
    --wall-time "$wall" \
    --solver "$SOLVER" \
    || echo "gpu_verify.py failed. The solver result is unchanged."
else
  echo "gpu_verify.py is missing. The solver result is unchanged."
fi

if [[ -n "$TMP" ]]; then
  mkdir -p "$OUT"
  rm -rf "$OUT/solved-case"
  mv "$WORK" "$OUT/solved-case"
  rm -rf "$TMP"
fi
exit "$solve_code"
