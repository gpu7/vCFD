#!/usr/bin/env bash
# Terminate a GPU worker. Refuses any instance that is not tagged Role=gpu-worker.
#   ./deploy/aws/gpu/teardown-gpu.sh --confirm
#   ./deploy/aws/gpu/teardown-gpu.sh --instance-id i-... --confirm
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
STATE="${VCFD_GPU_STATE_FILE:-$ROOT/deploy/aws/out/gpu-latest.env}"
REGION="${AWS_REGION:-${AWS_DEFAULT_REGION:-us-east-1}}"
INSTANCE_ID=""
CONFIRM=0
EXPLICIT_REGION=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --instance-id) INSTANCE_ID="$2"; shift 2 ;;
    --region) REGION="$2"; EXPLICIT_REGION=1; shift 2 ;;
    --state-file) STATE="$2"; shift 2 ;;
    --confirm) CONFIRM=1; shift ;;
    -h|--help)
      sed -n '1,12p' "$0" | sed 's/^# \{0,1\}//'
      exit 2
      ;;
    *) echo "Unknown arg: $1" >&2; exit 2 ;;
  esac
done

if [[ "$CONFIRM" -ne 1 ]]; then
  echo "Pass --confirm to terminate a Role=gpu-worker instance." >&2
  exit 2
fi

CLI_REGION="$REGION"
if [[ -z "$INSTANCE_ID" && -f "$STATE" ]]; then
  # shellcheck disable=SC1090
  source "$STATE"
fi
if [[ "$EXPLICIT_REGION" -eq 1 ]]; then
  REGION="$CLI_REGION"
fi
if [[ -z "$INSTANCE_ID" ]]; then
  echo "No GPU instance id. Pass --instance-id or run launch-gpu.sh first." >&2
  exit 1
fi

export AWS_DEFAULT_REGION="$REGION"
export AWS_REGION="$REGION"

ROLE="$(aws ec2 describe-instances --instance-ids "$INSTANCE_ID" \
  --query 'Reservations[0].Instances[0].Tags[?Key==`Role`].Value | [0]' \
  --output text)"
if [[ "$ROLE" != "gpu-worker" ]]; then
  echo "Refusing to terminate $INSTANCE_ID (Role=${ROLE}). Only Role=gpu-worker." >&2
  exit 1
fi

echo "==> Terminating GPU worker $INSTANCE_ID"
aws ec2 terminate-instances --instance-ids "$INSTANCE_ID"
aws ec2 wait instance-terminated --instance-ids "$INSTANCE_ID"
echo "==> Terminated $INSTANCE_ID"
