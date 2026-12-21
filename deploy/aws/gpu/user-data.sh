#!/bin/bash
# Cloud-init for a vCFD GPU worker. Not for ami-0e0b252141e2c2dbf.
# launch-gpu.sh fills the VCFD_* tokens before sending this file.
set -euo pipefail
exec > >(tee -a /var/log/vcfd-gpu-user-data.log) 2>&1

export DEBIAN_FRONTEND=noninteractive
export AWS_DEFAULT_REGION="__VCFD_REGION__"
export AWS_REGION="__VCFD_REGION__"
export VCFD_REGION="__VCFD_REGION__"
export VCFD_S3_BUCKET="__VCFD_S3_BUCKET__"
export VCFD_S3_PREFIX="__VCFD_S3_PREFIX__"
export VCFD_CASE_NAME="__VCFD_CASE_NAME__"
export VCFD_GPU_IMAGE="__VCFD_GPU_IMAGE__"
export VCFD_SOLVER="__VCFD_SOLVER__"
export VCFD_RUN_ID="__VCFD_RUN_ID__"
export VCFD_RESTART="__VCFD_RESTART__"
export VCFD_GPU_MAX_RUNTIME_SEC="__VCFD_GPU_MAX_RUNTIME_SEC__"

if [[ ! "$VCFD_GPU_MAX_RUNTIME_SEC" =~ ^[0-9]+$ || "$VCFD_GPU_MAX_RUNTIME_SEC" -lt 60 ]]; then
  echo "VCFD_GPU_MAX_RUNTIME_SEC must be an integer number of seconds, at least 60." >&2
  exit 1
fi

# Terminates this instance only. The id comes from instance metadata, which
# on an ephemeral worker is that worker. It is not the long-lived GPU host.
terminate_self() {
  local token iid
  token="$(curl -fsS -X PUT "http://169.254.169.254/latest/api/token" \
    -H "X-aws-ec2-metadata-token-ttl-seconds: 60" || true)"
  iid="$(curl -fsS -H "X-aws-ec2-metadata-token: ${token}" \
    http://169.254.169.254/latest/meta-data/instance-id || true)"
  if [[ -n "$iid" ]]; then
    aws ec2 terminate-instances --instance-ids "$iid" --region "$AWS_REGION" || true
  fi
}

# A hung apt, clone, or solve never reaches EXIT. This sleep signals the
# main shell so the trap still terminates the worker.
(
  sleep "$VCFD_GPU_MAX_RUNTIME_SEC"
  echo "GPU worker exceeded ${VCFD_GPU_MAX_RUNTIME_SEC}s."
  kill -TERM "$$" 2>/dev/null || true
) &
watchdog_pid=$!
trap 'kill "$watchdog_pid" 2>/dev/null || true; terminate_self' EXIT

apt-get update
apt-get install -y docker.io awscli git ca-certificates curl gpg
install -d -m 0755 /usr/share/keyrings
curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey \
  | gpg --dearmor -o /usr/share/keyrings/nvidia-container-toolkit-keyring.gpg
curl -fsSL https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list \
  | sed 's#deb https://#deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg] https://#g' \
  | tee /etc/apt/sources.list.d/nvidia-container-toolkit.list >/dev/null
apt-get update
apt-get install -y nvidia-container-toolkit
nvidia-ctk runtime configure --runtime=docker
systemctl restart docker

rm -rf /opt/vcfd
git clone --depth 1 --branch master https://github.com/gpu7/vCFD.git /opt/vcfd
if [[ ! -f /opt/vcfd/deploy/aws/gpu/run-worker.sh ]]; then
  echo "run-worker.sh missing on origin/master" \
    | aws s3 cp - "s3://${VCFD_S3_BUCKET}/${VCFD_S3_PREFIX}/worker.log" || true
  exit 1
fi
bash /opt/vcfd/deploy/aws/gpu/run-worker.sh
