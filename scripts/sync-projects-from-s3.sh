#!/usr/bin/env bash
# Download s3://vcfd-projects projects/ and workspace/ into this repo.
#
# Usage (from the Mac, repo root):
#   ./scripts/sync-projects-from-s3.sh
#   ./scripts/sync-projects-from-s3.sh --dry-run
#   ./scripts/sync-projects-from-s3.sh --profile NAME
#   AWS_PROFILE=NAME ./scripts/sync-projects-from-s3.sh
#
# Env:
#   VCFD_PROJECTS_BUCKET  default: vcfd-projects
#   AWS_REGION            default: us-east-1
#   AWS_PROFILE           optional
#
# Re-runs are safe. aws s3 sync does not delete files on either side.
# Does not read deploy/aws/out/latest.env.
set -euo pipefail

for arg in "$@"; do
  if [[ "$arg" == "-h" || "$arg" == "--help" ]]; then
    sed -n '2,16p' "$0" | sed 's/^# \{0,1\}//'
    exit 0
  fi
done

HERE="$(cd "$(dirname "$0")" && pwd)"
exec "$HERE/sync-projects-common.sh" download "$@"
