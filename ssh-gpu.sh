#!/usr/bin/env bash
set -euo pipefail

KEY="$HOME/.ssh/openfoam-gpu.pem"
# Permanent Elastic IP for Name=openfoam-gpu. See docs/aws.md.
IP="${VCFD_GPU_IP:-44.206.48.112}"

if [[ ! -f "$KEY" ]]; then
  echo "Key not found: $KEY" >&2
  exit 1
fi

echo "Connecting to $IP ..."
exec ssh -i "$KEY" -o StrictHostKeyChecking=accept-new ubuntu@"$IP"
