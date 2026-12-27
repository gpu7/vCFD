#!/usr/bin/env bash
# Launch a separate x86_64 Nvidia GPU worker for one staged case.
# Does not start MCP and does not use the voice AMI ami-0e0b252141e2c2dbf.
#
#   ./deploy/aws/gpu/launch-gpu.sh --dry-run
#   ./deploy/aws/gpu/launch-gpu.sh --case-dir cases/workspace/tandem30 --bucket my-bucket --confirm
#   ./deploy/aws/gpu/launch-gpu.sh --adapt-config cases/adapt/tandem_30ms.json \
#       --case-name tandem30 --bucket my-bucket --confirm
#   ./deploy/aws/gpu/launch-gpu.sh --s3-uri s3://bucket/projects/.../runs/ID --restart --confirm
#
# --dry-run prints the price and calls no AWS API. --confirm launches.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
cd "$ROOT"

REGION="${AWS_REGION:-${AWS_DEFAULT_REGION:-us-east-1}}"
INSTANCE_TYPE="g6.xlarge"
KEY_NAME="vcfd-ec2"
SG_NAME="vcfd-gpu-sg"
NAME_TAG="vcfd-gpu"
VOLUME_SIZE_GB=80
HOURS="1"
DRY_RUN=0
CONFIRM=0
RESTART=0
CHECKPOINT=0
BUCKET="${VCFD_S3_BUCKET:-}"
GPU_IMAGE="${VCFD_OPENFOAM_GPU_IMAGE:-}"
PROJECT="default"
CLIENT="default"
CASE_NAME=""
CASE_DIR=""
ADAPT_CONFIG=""
S3_URI=""
AMI_ID=""
INSTANCE_PROFILE=""
MY_IP_CIDR=""
RUN_ID=""
VOICE_AMI="ami-0e0b252141e2c2dbf"

usage() {
  sed -n '1,20p' "$0" | sed 's/^# \{0,1\}//'
  exit 2
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --region) REGION="$2"; shift 2 ;;
    --instance-type) INSTANCE_TYPE="$2"; shift 2 ;;
    --key-name) KEY_NAME="$2"; shift 2 ;;
    --hours) HOURS="$2"; shift 2 ;;
    --bucket) BUCKET="$2"; shift 2 ;;
    --gpu-image) GPU_IMAGE="$2"; shift 2 ;;
    --project) PROJECT="$2"; shift 2 ;;
    --client) CLIENT="$2"; shift 2 ;;
    --case-name) CASE_NAME="$2"; shift 2 ;;
    --case-dir) CASE_DIR="$2"; shift 2 ;;
    --adapt-config) ADAPT_CONFIG="$2"; shift 2 ;;
    --s3-uri) S3_URI="$2"; shift 2 ;;
    --ami-id) AMI_ID="$2"; shift 2 ;;
    --instance-profile) INSTANCE_PROFILE="$2"; shift 2 ;;
    --my-ip) MY_IP_CIDR="$2"; shift 2 ;;
    --run-id) RUN_ID="$2"; shift 2 ;;
    --volume-gb) VOLUME_SIZE_GB="$2"; shift 2 ;;
    --checkpoint) CHECKPOINT=1; shift ;;
    --restart) RESTART=1; shift ;;
    --dry-run) DRY_RUN=1; shift ;;
    --confirm) CONFIRM=1; shift ;;
    -h|--help) usage ;;
    *) echo "Unknown arg: $1" >&2; usage ;;
  esac
done

if [[ -n "${VCFD_PYTHON:-}" ]]; then
  py=("$VCFD_PYTHON")
elif command -v uv >/dev/null 2>&1; then
  py=(uv run python)
else
  py=(python3)
fi

if [[ ! "$VOLUME_SIZE_GB" =~ ^[1-9][0-9]*$ ]]; then
  echo "--volume-gb must be a positive integer." >&2
  exit 1
fi

ESTIMATE="$("${py[@]}" -m vcfd.gpu_run estimate --instance-type "$INSTANCE_TYPE" --hours "$HOURS")"
echo "Approximate cost (not a bill): $ESTIMATE"

if [[ "$DRY_RUN" -eq 1 ]]; then
  echo "Dry run. No instance, security group, or S3 object was created."
  echo "Voice AMI $VOICE_AMI is not used."
  exit 0
fi

if [[ "$CONFIRM" -ne 1 ]]; then
  echo "Pass --dry-run to print the plan, or --confirm to launch a GPU worker." >&2
  exit 2
fi

if [[ -z "$BUCKET" && -z "$S3_URI" ]]; then
  echo "A launch needs --bucket or VCFD_S3_BUCKET, or an existing --s3-uri." >&2
  exit 1
fi

export AWS_DEFAULT_REGION="$REGION"
export AWS_REGION="$REGION"

SOLVER="simpleFoam"
RECORD_DIR=""
if [[ -n "$S3_URI" ]]; then
  rest="${S3_URI#s3://}"
  BUCKET="${rest%%/*}"
  PREFIX="${rest#*/}"
  PREFIX="${PREFIX%/}"
  RUN_ID="${PREFIX##*/}"
  CASE_NAME="$(printf '%s\n' "$PREFIX" | awk -F/ '{for(i=1;i<=NF;i++) if($i=="cases") print $(i+1)}')"
  MANIFEST_JSON="$(aws s3 cp "s3://${BUCKET}/${PREFIX}/manifest.json" -)"
  SOLVER="$(printf '%s' "$MANIFEST_JSON" | "${py[@]}" -c 'import json,sys; print(json.load(sys.stdin).get("solver") or "simpleFoam")')"
  if [[ -z "$GPU_IMAGE" ]]; then
    GPU_IMAGE="$(printf '%s' "$MANIFEST_JSON" | "${py[@]}" -c 'import json,sys; print(json.load(sys.stdin).get("gpu_image") or "")')"
  fi
else
  if [[ -n "$ADAPT_CONFIG" ]]; then
    if [[ -z "$CASE_NAME" ]]; then
      echo "--adapt-config requires --case-name." >&2
      exit 1
    fi
    ADAPT_ROOT="$(mktemp -d)"
    "${py[@]}" "$ROOT/scripts/adapt_case.py" "$CASE_NAME" --config "$ADAPT_CONFIG" --cases-root "$ADAPT_ROOT" --classification public_demo
    CASE_DIR="$ADAPT_ROOT/$CASE_NAME"
  fi
  if [[ -z "$CASE_DIR" && -n "$CASE_NAME" ]]; then
    CASE_DIR="$ROOT/cases/workspace/$CASE_NAME"
  fi
  if [[ -z "$CASE_DIR" || ! -d "$CASE_DIR" ]]; then
    echo "Pass --case-dir, --adapt-config with --case-name, or --s3-uri." >&2
    exit 1
  fi
  RECORD_ROOT="$ROOT/deploy/aws/out/gpu-runs"
  mkdir -p "$RECORD_ROOT"
  STAGE_ARGS=(
    -m vcfd.gpu_run stage
    --case-dir "$CASE_DIR"
    --record-root "$RECORD_ROOT"
    --project "$PROJECT"
    --client "$CLIENT"
    --instance-type "$INSTANCE_TYPE"
    --hours "$HOURS"
    --gpu-image "$GPU_IMAGE"
    --bucket "$BUCKET"
    --region "$REGION"
  )
  if [[ -n "$RUN_ID" ]]; then
    STAGE_ARGS+=(--run-id "$RUN_ID")
  fi
  if [[ "$CHECKPOINT" -eq 1 ]]; then
    STAGE_ARGS+=(--checkpoint)
  fi
  STAGE_JSON="$("${py[@]}" "${STAGE_ARGS[@]}")"
  RUN_ID="$(printf '%s' "$STAGE_JSON" | "${py[@]}" -c 'import json,sys; print(json.load(sys.stdin)["run_id"])')"
  PREFIX="$(printf '%s' "$STAGE_JSON" | "${py[@]}" -c 'import json,sys; print(json.load(sys.stdin)["s3_prefix"])')"
  RECORD_DIR="$(printf '%s' "$STAGE_JSON" | "${py[@]}" -c 'import json,sys; print(json.load(sys.stdin)["record_dir"])')"
  SOLVER="$(printf '%s' "$STAGE_JSON" | "${py[@]}" -c 'import json,sys; print(json.load(sys.stdin)["solver"])')"
  CASE_NAME="$(basename "$CASE_DIR")"
  aws s3 cp "$RECORD_DIR/manifest.json" "s3://${BUCKET}/${PREFIX}/manifest.json"
  aws s3 cp "$RECORD_DIR/case.tar.gz" "s3://${BUCKET}/${PREFIX}/case.tar.gz"
  aws s3 cp "$RECORD_DIR/status.json" "s3://${BUCKET}/${PREFIX}/status.json"
fi

if [[ -z "$MY_IP_CIDR" ]]; then
  MY_IP="$(curl -fsS --max-time 5 https://checkip.amazonaws.com | tr -d '[:space:]' || true)"
  if [[ -z "$MY_IP" ]]; then
    echo "Could not detect this machine's IP. Pass --my-ip A.B.C.D/32." >&2
    exit 1
  fi
  MY_IP_CIDR="${MY_IP}/32"
fi
echo "==> SSH from $MY_IP_CIDR only"

echo "==> Account"
aws sts get-caller-identity

if [[ -z "$AMI_ID" ]]; then
  AMI_ID="$(aws ec2 describe-images \
    --owners amazon \
    --filters \
      "Name=name,Values=Deep Learning Base OSS Nvidia Driver GPU AMI (Ubuntu 22.04)*" \
      "Name=architecture,Values=x86_64" \
      "Name=state,Values=available" \
    --query 'sort_by(Images,&CreationDate)[-1].ImageId' \
    --output text)"
fi
if [[ -z "$AMI_ID" || "$AMI_ID" == "None" ]]; then
  echo "No Deep Learning AMI found. Pass --ami-id. Do not use $VOICE_AMI." >&2
  exit 1
fi
if [[ "$AMI_ID" == "$VOICE_AMI" ]]; then
  echo "Refusing to launch voice AMI $VOICE_AMI. Pass a separate x86_64 Nvidia AMI." >&2
  exit 1
fi
echo "==> AMI $AMI_ID"

VPC_ID="$(aws ec2 describe-vpcs --filters Name=isDefault,Values=true \
  --query 'Vpcs[0].VpcId' --output text)"
if [[ -z "$VPC_ID" || "$VPC_ID" == "None" ]]; then
  echo "No default VPC in $REGION." >&2
  exit 1
fi
SUBNET_ID="$(aws ec2 describe-subnets \
  --filters "Name=vpc-id,Values=$VPC_ID" "Name=default-for-az,Values=true" \
  --query 'Subnets[0].SubnetId' --output text)"
if [[ -z "$SUBNET_ID" || "$SUBNET_ID" == "None" ]]; then
  SUBNET_ID="$(aws ec2 describe-subnets --filters "Name=vpc-id,Values=$VPC_ID" \
    --query 'Subnets[0].SubnetId' --output text)"
fi

KEY_FILE="$HOME/.ssh/${KEY_NAME}.pem"
if ! aws ec2 describe-key-pairs --key-names "$KEY_NAME" >/dev/null 2>&1; then
  mkdir -p "$HOME/.ssh"
  echo "==> Creating key pair $KEY_NAME -> $KEY_FILE"
  aws ec2 create-key-pair --key-name "$KEY_NAME" --query 'KeyMaterial' --output text > "$KEY_FILE"
  chmod 600 "$KEY_FILE"
else
  echo "==> Using existing key pair $KEY_NAME"
fi

SG_ID="$(aws ec2 describe-security-groups \
  --filters "Name=group-name,Values=$SG_NAME" "Name=vpc-id,Values=$VPC_ID" \
  --query 'SecurityGroups[0].GroupId' --output text 2>/dev/null || true)"
if [[ -z "$SG_ID" || "$SG_ID" == "None" ]]; then
  echo "==> Creating security group $SG_NAME (SSH only)"
  SG_ID="$(aws ec2 create-security-group \
    --group-name "$SG_NAME" \
    --description "vCFD GPU worker SSH" \
    --vpc-id "$VPC_ID" \
    --query 'GroupId' --output text)"
  aws ec2 create-tags --resources "$SG_ID" \
    --tags "Key=Name,Value=$SG_NAME" "Key=Project,Value=vCFD" "Key=Role,Value=gpu-worker"
  aws ec2 authorize-security-group-ingress --group-id "$SG_ID" \
    --ip-permissions \
    "IpProtocol=tcp,FromPort=22,ToPort=22,IpRanges=[{CidrIp=${MY_IP_CIDR},Description=SSH}]" \
    >/dev/null
else
  echo "==> Reusing security group $SG_ID"
fi

RESTART_FLAG="0"
if [[ "$RESTART" -eq 1 ]]; then
  RESTART_FLAG="1"
fi
RENDERED="$(mktemp)"
export VCFD_GPU_BUCKET="$BUCKET"
export VCFD_GPU_PREFIX="$PREFIX"
export VCFD_GPU_CASE="$CASE_NAME"
export VCFD_GPU_IMAGE_VALUE="$GPU_IMAGE"
export VCFD_GPU_REGION="$REGION"
export VCFD_GPU_SOLVER="$SOLVER"
export VCFD_GPU_RUN_ID="$RUN_ID"
export VCFD_GPU_RESTART="$RESTART_FLAG"
export VCFD_GPU_HOURS="$HOURS"
export VCFD_GPU_MAX_RUNTIME_SEC="$("${py[@]}" -c 'import os
from vcfd.gpu_run import max_runtime_sec
print(max_runtime_sec(float(os.environ["VCFD_GPU_HOURS"])))')"
"${py[@]}" -c '
import os
from pathlib import Path
from vcfd.gpu_run import render_user_data
template = Path("deploy/aws/gpu/user-data.sh").read_text(encoding="utf-8")
values = {
    "VCFD_S3_BUCKET": os.environ["VCFD_GPU_BUCKET"],
    "VCFD_S3_PREFIX": os.environ["VCFD_GPU_PREFIX"],
    "VCFD_CASE_NAME": os.environ["VCFD_GPU_CASE"],
    "VCFD_GPU_IMAGE": os.environ["VCFD_GPU_IMAGE_VALUE"],
    "VCFD_REGION": os.environ["VCFD_GPU_REGION"],
    "VCFD_SOLVER": os.environ["VCFD_GPU_SOLVER"],
    "VCFD_RUN_ID": os.environ["VCFD_GPU_RUN_ID"],
    "VCFD_RESTART": os.environ["VCFD_GPU_RESTART"],
    "VCFD_GPU_MAX_RUNTIME_SEC": os.environ["VCFD_GPU_MAX_RUNTIME_SEC"],
}
print(render_user_data(template, values), end="")
' > "$RENDERED"

ROOT_DEV="$(aws ec2 describe-images --image-ids "$AMI_ID" \
  --query 'Images[0].RootDeviceName' --output text)"

echo "==> Launching GPU worker $INSTANCE_TYPE for run $RUN_ID"
RUN_CMD=(
  aws ec2 run-instances
  --image-id "$AMI_ID"
  --instance-type "$INSTANCE_TYPE"
  --key-name "$KEY_NAME"
  --security-group-ids "$SG_ID"
  --subnet-id "$SUBNET_ID"
  --associate-public-ip-address
  --metadata-options "HttpTokens=required,HttpPutResponseHopLimit=1,HttpEndpoint=enabled"
  --block-device-mappings "[{\"DeviceName\":\"${ROOT_DEV}\",\"Ebs\":{\"VolumeSize\":${VOLUME_SIZE_GB},\"VolumeType\":\"gp3\",\"DeleteOnTermination\":true,\"Encrypted\":true}}]"
  --user-data "file://${RENDERED}"
)
if [[ -n "$INSTANCE_PROFILE" ]]; then
  RUN_CMD+=(--iam-instance-profile "Name=${INSTANCE_PROFILE}")
fi
RUN_CMD+=(
  --tag-specifications "ResourceType=instance,Tags=[{Key=Name,Value=${NAME_TAG}},{Key=Project,Value=vCFD},{Key=Role,Value=gpu-worker},{Key=RunId,Value=${RUN_ID}}]"
  --query 'Instances[0].InstanceId'
  --output text
)
INSTANCE_ID="$("${RUN_CMD[@]}")"
rm -f "$RENDERED"

aws ec2 wait instance-running --instance-ids "$INSTANCE_ID"
PUBLIC_IP="$(aws ec2 describe-instances --instance-ids "$INSTANCE_ID" \
  --query 'Reservations[0].Instances[0].PublicIpAddress' --output text)"

OUT_DIR="$ROOT/deploy/aws/out"
mkdir -p "$OUT_DIR"
STATE_FILE="$OUT_DIR/gpu-latest.env"
cat > "$STATE_FILE" <<EOF
INSTANCE_ID=$INSTANCE_ID
REGION=$REGION
PUBLIC_IP=$PUBLIC_IP
INSTANCE_TYPE=$INSTANCE_TYPE
RUN_ID=$RUN_ID
CASE_NAME=$CASE_NAME
S3_URI=s3://${BUCKET}/${PREFIX}
AMI_ID=$AMI_ID
SG_ID=$SG_ID
LAUNCHED_AT=$(date -u +%Y-%m-%dT%H:%M:%SZ)
EOF
chmod 600 "$STATE_FILE"

if [[ -n "$RECORD_DIR" ]]; then
  STATUS="launching" MESSAGE="Instance ${INSTANCE_ID} is running user-data." \
    RUN_JSON_ID="$RUN_ID" RECORD_DIR="$RECORD_DIR" "${py[@]}" -c '
import json, os
from pathlib import Path
path = Path(os.environ["RECORD_DIR"]) / "status.json"
path.write_text(json.dumps({
    "run_id": os.environ["RUN_JSON_ID"],
    "status": os.environ["STATUS"],
    "message": os.environ["MESSAGE"],
    "instance_started": True,
}) + "\n")
'
  aws s3 cp "$RECORD_DIR/status.json" "s3://${BUCKET}/${PREFIX}/status.json"
fi

echo "==> Worker $INSTANCE_ID at $PUBLIC_IP"
echo "    SSH: ssh -i $KEY_FILE ubuntu@$PUBLIC_IP"
echo "    Status: ./deploy/aws/gpu/status-gpu.sh"
echo "    Case: s3://${BUCKET}/${PREFIX}"
echo "    The voice AMI was not modified. This host does not run MCP."
