#!/usr/bin/env bash
# Client S3 path for inputs, results, and deliverables.
# Preview is the default. Pass --confirm to transfer.
# Compatible with macOS default bash 3.2.
#
#   ./scripts/client-s3.sh upload-inputs --client-id example-client \
#     --case-name run1 --source-dir "$HOME/.vcfd/clients/example-client/incoming"
#   ./scripts/client-s3.sh fetch-inputs --client-id example-client --case-name run1
#   ./scripts/client-s3.sh apply-inputs --client-id example-client --case-name run1
#   ./scripts/client-s3.sh archive --case-name run1 --client-id example-client
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" || $# -eq 0 ]]; then
  sed -n '1,12p' "$0" | sed 's/^# \{0,1\}//'
  echo
  echo "Usage: $0 upload-inputs|fetch-inputs|apply-inputs|archive [options]"
  exit 2
fi

if ! command -v uv >/dev/null 2>&1; then
  for candidate in \
    "${HOME}/.local/bin/uv" \
    /usr/local/bin/uv \
    /opt/uv/bin/uv
  do
    if [[ -x "$candidate" ]]; then
      PATH="$(dirname "$candidate"):${PATH}"
      export PATH
      break
    fi
  done
fi

if command -v uv >/dev/null 2>&1; then
  exec uv run --directory "$ROOT" python -m vcfd.client_s3 "$@"
fi

export PYTHONPATH="${ROOT}/src${PYTHONPATH:+:${PYTHONPATH}}"
exec python3 -m vcfd.client_s3 "$@"
