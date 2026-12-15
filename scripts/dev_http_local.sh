#!/usr/bin/env bash
# Local HTTP MCP on this Mac for an operator-owned HTTPS tunnel.
# Does not start a tunnel, print a token, or launch AWS.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

export VCFD_CASES_ROOT="${VCFD_CASES_ROOT:-$ROOT/cases/workspace}"
export VCFD_TEMPLATES_ROOT="${VCFD_TEMPLATES_ROOT:-$ROOT/cases/templates}"
export VCFD_JOBS_ROOT="${VCFD_JOBS_ROOT:-$ROOT/.vcfd/jobs}"
export VCFD_OPENFOAM_MODE="${VCFD_OPENFOAM_MODE:-docker}"
export VCFD_OPENFOAM_DOCKER_IMAGE="${VCFD_OPENFOAM_DOCKER_IMAGE:-opencfd/openfoam-default:2506}"
export VCFD_OPENFOAM_RUNTIME="${VCFD_OPENFOAM_RUNTIME:-cpu}"
export VCFD_TRANSPORT=http
export VCFD_HOST="${VCFD_HOST:-127.0.0.1}"
export VCFD_PORT="${VCFD_PORT:-8000}"

if [[ "$VCFD_OPENFOAM_RUNTIME" == "gpu" ]]; then
  echo "This Mac listener stays on CPU. Stage a GPU worker with deploy/aws/gpu/launch-gpu.sh." >&2
  exit 1
fi

token="${VCFD_AUTH_TOKEN:-}"
case "$VCFD_HOST" in
  0.0.0.0|::|"*")
    if [[ -z "$token" ]]; then
      echo "Refusing to listen on ${VCFD_HOST} without VCFD_AUTH_TOKEN." >&2
      exit 1
    fi
    ;;
esac

if [[ -z "$token" ]]; then
  echo "VCFD_AUTH_TOKEN is empty. Listening on ${VCFD_HOST}:${VCFD_PORT} only. Do not tunnel this process." >&2
else
  echo "Listening on ${VCFD_HOST}:${VCFD_PORT} with bearer auth. Tunnel that address yourself. The token is not printed." >&2
fi

exec uv run vcfd serve --transport http --host "$VCFD_HOST" --port "$VCFD_PORT"
