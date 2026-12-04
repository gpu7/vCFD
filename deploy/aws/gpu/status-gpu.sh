#!/usr/bin/env bash
# Show the latest GPU worker. Does not read the voice-host state file.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
STATE="${VCFD_GPU_STATE_FILE:-$ROOT/deploy/aws/out/gpu-latest.env}"

if [[ ! -f "$STATE" ]]; then
  echo "No GPU worker state file at $STATE."
  echo "The voice host uses a different state file and is not read here."
  exit 0
fi

# shellcheck disable=SC1090
source "$STATE"
export AWS_DEFAULT_REGION="${REGION:-us-east-1}"
export AWS_REGION="${REGION:-us-east-1}"

if [[ -z "${INSTANCE_ID:-}" ]]; then
  echo "State file has no INSTANCE_ID." >&2
  exit 1
fi

echo "==> $INSTANCE_ID type ${INSTANCE_TYPE:-unknown} run ${RUN_ID:-unknown}"
aws ec2 describe-instances --instance-ids "$INSTANCE_ID" \
  --query 'Reservations[0].Instances[0].{State:State.Name,Type:InstanceType,Role:Tags[?Key==`Role`].Value|[0]}' \
  --output table

if [[ -n "${S3_URI:-}" ]]; then
  echo "==> $S3_URI/status.json"
  aws s3 cp "${S3_URI}/status.json" - || echo "No status.json yet."
fi
