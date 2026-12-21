#!/usr/bin/env bash
# update-aws-sg-my-ip.sh — openfoam-gpu
#
# Detect this machine's public IPv4 and update the openfoam-gpu security group
# so SSH allows that /32. Authorize the new address first, then revoke older
# TCP 22 /32 rules whose description is "operator SSH". Port 8000 is never opened.
#
# Usage (on the Mac, after the home address changes):
#   ./scripts/update-aws-sg-my-ip.sh --dry-run
#   ./scripts/update-aws-sg-my-ip.sh
#   ./update-aws-sg-my-ip.sh
#   MY_IP=203.0.113.10 ./scripts/update-aws-sg-my-ip.sh
#
# Config file (no tokens): deploy/aws/openfoam-gpu.env
# Environment variables override the file:
#   AWS_REGION   default: us-east-1
#   SG_ID        default: sg-0941ac19f0a0f1eea
#   SG_NAME      used only when SG_ID is empty
#   MY_IP        default: checkip.amazonaws.com, then ifconfig.me
#
# State is recorded in ~/.config/vcfd/last-sg-ip.
# Does not read deploy/aws/out/latest.env. That file belongs to the voice host.
#
# Requires: aws CLI, python3, curl, and ec2:Authorize/Revoke/Describe on the group.

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CONFIG="$ROOT/deploy/aws/openfoam-gpu.env"

DRY_RUN=0
for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY_RUN=1 ;;
    -h|--help)
      sed -n '2,25p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *)
      echo "Unknown option: $arg" >&2
      exit 1
      ;;
  esac
done

ENV_REGION="${AWS_REGION:-}"
ENV_SG_ID="${SG_ID:-}"
ENV_SG_NAME="${SG_NAME:-}"

if [[ -f "$CONFIG" ]]; then
  # shellcheck disable=SC1090
  set +u
  # shellcheck source=deploy/aws/openfoam-gpu.env
  source "$CONFIG"
  set -u
fi

AWS_REGION="${ENV_REGION:-${AWS_REGION:-us-east-1}}"
SG_ID="${ENV_SG_ID:-${SG_ID:-sg-0941ac19f0a0f1eea}}"
SG_NAME="${ENV_SG_NAME:-${SG_NAME:-openfoam-gpu-20261218082702}}"

if [[ -n "${PORTS:-}" && "$PORTS" != "22" ]]; then
  echo "Refuse PORTS=$PORTS. This script manages TCP 22 only and does not open port 8000." >&2
  exit 1
fi

export AWS_PAGER=""
export AWS_CLI_AUTO_PROMPT=off
export AWS_DEFAULT_REGION="$AWS_REGION"
export AWS_REGION

valid_ip() {
  [[ "$1" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ && "$1" != "0.0.0.0" ]]
}

if [[ -n "${MY_IP:-}" ]]; then
  if ! valid_ip "$MY_IP"; then
    echo "Refuse MY_IP=$MY_IP. Use one public host address." >&2
    exit 1
  fi
else
  for cmd in curl; do
    command -v "$cmd" >/dev/null 2>&1 || {
      echo "Missing required command: $cmd" >&2
      exit 1
    }
  done
  MY_IP="$(curl -4 -sS --max-time 10 https://checkip.amazonaws.com | tr -d '[:space:]' || true)"
  if ! valid_ip "$MY_IP"; then
    MY_IP="$(curl -4 -sS --max-time 10 https://ifconfig.me | tr -d '[:space:]' || true)"
  fi
  if ! valid_ip "$MY_IP"; then
    echo "Could not detect a public IPv4 address. Set MY_IP=x.x.x.x" >&2
    exit 1
  fi
fi
MY_CIDR="${MY_IP}/32"

for cmd in aws python3; do
  command -v "$cmd" >/dev/null 2>&1 || {
    echo "Missing required command: $cmd" >&2
    exit 1
  }
done

if [[ -z "$SG_ID" ]]; then
  if [[ -z "$SG_NAME" ]]; then
    echo "Set SG_ID or SG_NAME." >&2
    exit 1
  fi
  SG_ID="$(aws ec2 describe-security-groups \
    --region "$AWS_REGION" \
    --filters "Name=group-name,Values=$SG_NAME" \
    --query 'SecurityGroups[0].GroupId' \
    --output text)"
  if [[ -z "$SG_ID" || "$SG_ID" == "None" ]]; then
    echo "No security group named $SG_NAME in $AWS_REGION." >&2
    exit 1
  fi
fi

echo "=== update-aws-sg-my-ip (openfoam-gpu) ==="
echo "Region:  $AWS_REGION"
echo "SG:      $SG_ID"
echo "Name:    $SG_NAME"
echo "New IP:  $MY_CIDR"
echo "Port:    22"
echo "Dry-run: $DRY_RUN"
echo ""

WORKDIR=$(mktemp -d)
trap 'rm -rf "$WORKDIR"' EXIT
SG_JSON="$WORKDIR/sg.json"
PLAN_JSON="$WORKDIR/plan.json"

aws ec2 describe-security-groups \
  --region "$AWS_REGION" \
  --group-ids "$SG_ID" \
  --output json >"$SG_JSON"

MY_CIDR="$MY_CIDR" PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}" \
  python3 - "$SG_JSON" "$PLAN_JSON" <<'PY'
import json
import os
import sys

from scripts.sg_ssh_plan import plan_ssh_update

sg_path, plan_path = sys.argv[1], sys.argv[2]
with open(sg_path, encoding="utf-8") as handle:
    doc = json.load(handle)
permissions = []
for group in doc.get("SecurityGroups", []):
    permissions.extend(group.get("IpPermissions") or [])
out = plan_ssh_update(permissions, os.environ["MY_CIDR"])
with open(plan_path, "w", encoding="utf-8") as handle:
    json.dump(out, handle, indent=2)
PY

python3 - "$PLAN_JSON" "$MY_CIDR" <<'PY'
import json
import sys

plan = json.load(open(sys.argv[1], encoding="utf-8"))
my = sys.argv[2]
desc = plan["description"]
print("Plan:")
if not plan["add"] and not plan["revoke"]:
    print(f"  No changes. tcp/22 already allows {my}.")
else:
    if plan["add"]:
        print(f"  + authorize tcp/22 from {my}  ({desc})")
    for rule in plan["revoke"]:
        print(f"  - revoke   tcp/{rule['port']} from {rule['cidr']}")
PY

if [[ "$DRY_RUN" -eq 1 ]]; then
  echo ""
  echo "Dry-run only. Re-run without --dry-run to apply."
  exit 0
fi

DESC="$(python3 -c "import json; print(json.load(open('$PLAN_JSON'))['description'])")"

while IFS= read -r port; do
  [[ -z "$port" ]] && continue
  echo "Authorizing tcp/$port $MY_CIDR ..."
  if ! aws ec2 authorize-security-group-ingress \
    --region "$AWS_REGION" \
    --group-id "$SG_ID" \
    --ip-permissions "[{\"IpProtocol\":\"tcp\",\"FromPort\":${port},\"ToPort\":${port},\"IpRanges\":[{\"CidrIp\":\"${MY_CIDR}\",\"Description\":\"${DESC}\"}]}]"; then
    echo "  (authorize failed or already exists — continuing)"
  fi
done < <(python3 -c "import json; p=json.load(open('$PLAN_JSON')); print('22' if p['add'] else '')")

while IFS= read -r line; do
  [[ -z "$line" ]] && continue
  port=${line%% *}
  cidr=${line#* }
  echo "Revoking tcp/$port $cidr ..."
  if ! aws ec2 revoke-security-group-ingress \
    --region "$AWS_REGION" \
    --group-id "$SG_ID" \
    --protocol tcp \
    --port "$port" \
    --cidr "$cidr"; then
    echo "  (revoke failed — check manually)"
  fi
done < <(python3 -c "import json; print('\n'.join(f\"{r['port']} {r['cidr']}\" for r in json.load(open('$PLAN_JSON'))['revoke']))")

STATE_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/vcfd"
mkdir -p "$STATE_DIR"
echo "$MY_IP" >"$STATE_DIR/last-sg-ip"

echo ""
echo "Done. Recorded IP in $STATE_DIR/last-sg-ip"
echo ""
aws ec2 describe-security-groups --region "$AWS_REGION" --group-ids "$SG_ID" \
  --query 'SecurityGroups[0].IpPermissions[?FromPort==`22`].{Port:FromPort,Ranges:IpRanges[].{Cidr:CidrIp,Desc:Description}}' \
  --output table
