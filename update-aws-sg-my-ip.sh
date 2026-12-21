#!/usr/bin/env bash
# Run the openfoam-gpu SSH updater. See scripts/update-aws-sg-my-ip.sh.
set -euo pipefail
exec "$(cd "$(dirname "$0")" && pwd)/scripts/update-aws-sg-my-ip.sh" "$@"
