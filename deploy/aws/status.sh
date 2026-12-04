#!/usr/bin/env bash
# Show status of the latest launched vCFD instance.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
STATE="${1:-$ROOT/deploy/aws/out/latest.env}"

if [[ ! -f "$STATE" ]]; then
  echo "No state file at $STATE" >&2
  exit 1
fi
# shellcheck disable=SC1090
source "$STATE"
export AWS_DEFAULT_REGION="${REGION:-us-east-1}"

echo "State: $STATE"
echo "Instance: ${INSTANCE_ID:-?}"
aws ec2 describe-instances --instance-ids "$INSTANCE_ID" \
  --query 'Reservations[0].Instances[0].{State:State.Name,IP:PublicIpAddress,Type:InstanceType,AZ:Placement.AvailabilityZone}' \
  --output table

# Approximate us-east-1 Linux on-demand rates, December 2026. Not a bill.
# EBS, data transfer, and elastic IP charges are not included.
LAUNCH_META="$(aws ec2 describe-instances --instance-ids "$INSTANCE_ID" \
  --query 'Reservations[0].Instances[0].[InstanceType,LaunchTime]' --output text)"
ITYPE="${LAUNCH_META%%[[:space:]]*}"
LAUNCH_TIME="${LAUNCH_META##*[[:space:]]}"
if command -v python3 >/dev/null 2>&1; then
  ITYPE="$ITYPE" LAUNCH_TIME="$LAUNCH_TIME" python3 - <<'PY'
import os
from datetime import datetime, timezone

rates = {
    "c7g.large": 0.0725,
    "c7g.xlarge": 0.1450,
    "c7g.2xlarge": 0.2900,
    "c6i.xlarge": 0.1700,
}
itype = os.environ.get("ITYPE", "")
raw = os.environ.get("LAUNCH_TIME", "")
print(f"Launched: {raw}")
try:
    started = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    if started.tzinfo is None:
        started = started.replace(tzinfo=timezone.utc)
    hours = int((datetime.now(timezone.utc) - started).total_seconds() // 3600)
    if hours < 0:
        hours = 0
    print(f"Uptime: {hours} whole hours")
except ValueError:
    hours = None
    print("Uptime: could not parse launch time")
rate = rates.get(itype)
if rate is None:
    print(f"Instance type {itype}: no approximate rate in this script.")
elif hours is not None:
    print(
        f"Approximate on-demand us-east-1 Linux {itype}: "
        f"${rate:.4f}/hr (not a bill, rates as of 2026-12)."
    )
    print(f"Approximate compute since launch: ${hours * rate:.2f}")
PY
fi

if [[ -n "${PUBLIC_IP:-}" && -n "${KEY_FILE:-}" && -f "${KEY_FILE}" ]]; then
  echo
  echo "Remote docker compose:"
  ssh -o StrictHostKeyChecking=accept-new -o ConnectTimeout=8 -o BatchMode=yes \
    -i "$KEY_FILE" "ubuntu@${PUBLIC_IP}" \
    "sudo docker compose -f /opt/vcfd/deploy/aws/docker-compose.prod.yml ps; \
     test -f /var/lib/vcfd-ready && cat /var/lib/vcfd-ready || echo 'not ready yet'; \
     sudo tail -20 /var/log/vcfd-user-data.log 2>/dev/null || true; \
     sudo tail -20 /var/log/vcfd-voice-boot.log 2>/dev/null || true" || \
    echo "(SSH not ready yet)"
fi

echo
echo "MCP URL: ${MCP_URL_HTTP:-http://${PUBLIC_IP}/mcp}"
echo "Token file: $ROOT/deploy/aws/out/latest.token"
