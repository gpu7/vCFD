#!/usr/bin/env bash
set -euo pipefail

KEY="$HOME/.ssh/openfoam-gpu.pem"
REGION="us-east-1"
KEY_NAME="openfoam-gpu"

if [[ ! -f "$KEY" ]]; then
  echo "Key not found: $KEY" >&2
  exit 1
fi

IP=$(aws ec2 describe-instances --region "$REGION" \
  --filters "Name=key-name,Values=$KEY_NAME" "Name=instance-state-name,Values=running" \
  --query "Reservations[].Instances[].PublicIpAddress" --output text)

if [[ -z "$IP" || "$IP" == "None" ]]; then
  echo "No running openfoam-gpu instance found in $REGION." >&2
  exit 1
fi

echo "Connecting to $IP ..."
exec ssh -i "$KEY" -o StrictHostKeyChecking=accept-new ubuntu@"$IP"
