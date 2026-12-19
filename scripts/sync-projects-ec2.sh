#!/usr/bin/env bash
# Pull projects/ and workspace/ onto this host. Run on openfoam-gpu after SSH.
# To publish this host's workspace, run ./scripts/sync-projects-to-s3.sh here.
#
# Usage (on the instance, repo root):
#   ./scripts/sync-projects-ec2.sh
#   ./scripts/sync-projects-ec2.sh --dry-run
#   ./scripts/sync-projects-ec2.sh --profile NAME
#
# Same bucket, region, and profile rules as sync-projects-from-s3.sh.
# Does not read deploy/aws/out/latest.env.
set -euo pipefail

for arg in "$@"; do
  if [[ "$arg" == "-h" || "$arg" == "--help" ]]; then
    sed -n '2,11p' "$0" | sed 's/^# \{0,1\}//'
    exit 0
  fi
done

echo "Pulling projects/ and workspace/ from S3 onto this host." >&2
HERE="$(cd "$(dirname "$0")" && pwd)"
exec "$HERE/sync-projects-common.sh" download "$@"
