#!/usr/bin/env bash
# Download one staged case, probe the GPU, and run OpenFOAM if a GPU image is set.
# deploy/aws/gpu/user-data.sh calls this. It can also be re-run over SSH. It does not start MCP.
set -euo pipefail

if [[ -z "${VCFD_REGION:-}" ]]; then
  VCFD_REGION="${AWS_REGION:-${AWS_DEFAULT_REGION:-}}"
  export VCFD_REGION
fi

: "${VCFD_S3_BUCKET:?Set VCFD_S3_BUCKET}"
: "${VCFD_S3_PREFIX:?Set VCFD_S3_PREFIX}"
: "${VCFD_CASE_NAME:?Set VCFD_CASE_NAME}"
: "${VCFD_REGION:?Set VCFD_REGION}"
: "${VCFD_RUN_ID:?Set VCFD_RUN_ID}"

export AWS_DEFAULT_REGION="$VCFD_REGION"
export AWS_REGION="$VCFD_REGION"
SOLVER="${VCFD_SOLVER:-simpleFoam}"
GPU_IMAGE="${VCFD_GPU_IMAGE:-}"
RESTART="${VCFD_RESTART:-0}"
PROBE="${VCFD_CUDA_PROBE_IMAGE:-nvidia/cuda:12.4.1-base-ubuntu22.04}"
GPUS="${VCFD_OPENFOAM_GPUS:-all}"
WORKDIR=/var/lib/vcfd
mkdir -p "$WORKDIR"
LOG="$WORKDIR/worker.log"
exec > >(tee -a "$LOG") 2>&1

write_status() {
  STATUS="$1" MESSAGE="$2" python3 -c '
import json, os
from pathlib import Path
Path("/var/lib/vcfd/status.json").write_text(json.dumps({
    "run_id": os.environ["VCFD_RUN_ID"],
    "status": os.environ["STATUS"],
    "message": os.environ["MESSAGE"],
}) + "\n")
'
  aws s3 cp /var/lib/vcfd/status.json \
    "s3://${VCFD_S3_BUCKET}/${VCFD_S3_PREFIX}/status.json" || true
}

upload_log() {
  aws s3 cp "$LOG" "s3://${VCFD_S3_BUCKET}/${VCFD_S3_PREFIX}/worker.log" || true
}

upload_artifact() {
  local path="$1"
  local name
  name="$(basename "$path")"
  if [[ -f "$path" ]]; then
    aws s3 cp "$path" "s3://${VCFD_S3_BUCKET}/${VCFD_S3_PREFIX}/${name}" || true
  fi
}

if [[ ! "$VCFD_CASE_NAME" =~ ^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$ ]]; then
  write_status failed "Case name is not allowed."
  upload_log
  exit 1
fi
if [[ ! "$SOLVER" =~ ^[A-Za-z][A-Za-z0-9]{0,31}$ ]]; then
  write_status failed "Solver name is not allowed."
  upload_log
  exit 1
fi

write_status running "Worker started for ${VCFD_CASE_NAME}."

ARCHIVE="$WORKDIR/input.tar.gz"
if [[ "$RESTART" == "1" ]]; then
  aws s3 cp "s3://${VCFD_S3_BUCKET}/${VCFD_S3_PREFIX}/results.tar.gz" "$ARCHIVE" \
    || aws s3 cp "s3://${VCFD_S3_BUCKET}/${VCFD_S3_PREFIX}/case.tar.gz" "$ARCHIVE"
else
  aws s3 cp "s3://${VCFD_S3_BUCKET}/${VCFD_S3_PREFIX}/case.tar.gz" "$ARCHIVE"
fi
rm -rf "$WORKDIR/case"
mkdir -p "$WORKDIR/case"
python3 - "$ARCHIVE" <<'PY'
import sys
import tarfile
from pathlib import Path

archive = sys.argv[1]
with tarfile.open(archive) as tar:
    for member in tar.getmembers():
        parts = Path(member.name).parts
        unsafe = (
            not member.name
            or member.name.startswith("/")
            or ".." in parts
            or any(part.startswith("processor") for part in parts)
            or member.issym()
            or member.islnk()
        )
        if unsafe:
            raise SystemExit(f"Unsafe path in case archive: {member.name}")
PY
tar -xzf "$ARCHIVE" -C "$WORKDIR/case"
CASE="$WORKDIR/case/$VCFD_CASE_NAME"
if [[ ! -d "$CASE" ]]; then
  write_status failed "Case directory was not in the archive."
  upload_log
  exit 1
fi

PROBE_LOG="$WORKDIR/nvidia-smi.txt"
set +e
docker run --rm --gpus "$GPUS" "$PROBE" nvidia-smi >"$PROBE_LOG" 2>&1
probe_code=$?
set -e
cat "$PROBE_LOG" || true
aws s3 cp "$PROBE_LOG" "s3://${VCFD_S3_BUCKET}/${VCFD_S3_PREFIX}/nvidia-smi.txt" || true
if [[ "$probe_code" -ne 0 ]]; then
  write_status failed "nvidia-smi in ${PROBE} failed."
  upload_log
  exit 1
fi

if [[ -z "$GPU_IMAGE" ]]; then
  write_status failed \
    "VCFD_OPENFOAM_GPU_IMAGE is empty. nvidia-smi succeeded. No solver was started. opencfd/openfoam-default:2506 has no CUDA."
  upload_log
  exit 1
fi

ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
VERIFY="$ROOT/scripts/verify-gpu-solve.sh"
if [[ ! -f "$VERIFY" && -f /opt/vcfd/scripts/verify-gpu-solve.sh ]]; then
  VERIFY=/opt/vcfd/scripts/verify-gpu-solve.sh
fi
if [[ ! -f "$VERIFY" ]]; then
  write_status failed "verify-gpu-solve.sh is missing."
  upload_log
  exit 1
fi

VERIFY_ARGS=(
  --in-place
  --case "$CASE"
  --image "$GPU_IMAGE"
  --solver "$SOLVER"
  --out "$WORKDIR"
  --gpus "$GPUS"
)
if [[ "$RESTART" == "1" ]]; then
  VERIFY_ARGS+=(--restart)
fi
set +e
bash "$VERIFY" "${VERIFY_ARGS[@]}"
solve_code=$?
set -e

upload_artifact "$WORKDIR/gpu_verification.json"
upload_artifact "$WORKDIR/nvidia-smi-during-solve.csv"
upload_artifact "$WORKDIR/nvidia-smi-apps.csv"
upload_artifact "$WORKDIR/nvidia-smi-before.txt"
upload_artifact "$WORKDIR/log.${SOLVER}"
tar -C "$WORKDIR/case" -czf "$WORKDIR/results.tar.gz" --exclude='processor*' "$VCFD_CASE_NAME"
aws s3 cp "$WORKDIR/results.tar.gz" "s3://${VCFD_S3_BUCKET}/${VCFD_S3_PREFIX}/results.tar.gz" || true
upload_log
if [[ "$solve_code" -ne 0 ]]; then
  write_status failed "Solver command exited ${solve_code}. Partial results were uploaded."
  exit "$solve_code"
fi
write_status finished "Solver finished. Results and gpu_verification.json uploaded."
