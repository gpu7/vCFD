#!/usr/bin/env bash
# Package a client-deliverable OpenFOAM case and mesh archive.
#
#   ./scripts/package_client_case.sh cases/workspace/pipe1
#   ./scripts/package_client_case.sh cases/workspace/pipe1 --format gz
#   ./scripts/package_client_case.sh cases/workspace/pipe1 --include-latest-time
#
# Default format is .tar.zst when zstd is installed, otherwise .tar.gz.
# Default contents: 0/ or 0.orig/, constant/, system/, plus optional Allrun,
# Allclean, README.md, case.yaml, RESULTS.md, log.checkMesh, analysis/, and
# renders/. Solved time directories after 0/ stay out unless
# --include-latest-time is passed. Secrets, processor dirs, VTK, and vCFD
# automation paths are never copied.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" || $# -eq 0 ]]; then
  sed -n '1,16p' "$0" | sed 's/^# \{0,1\}//'
  echo
  echo "Usage: $0 CASE_DIR [--output-dir DIR] [--format gz|zst] [--include-latest-time]"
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
  exec uv run --directory "$ROOT" python -m vcfd.packager "$@"
fi

export PYTHONPATH="${ROOT}/src${PYTHONPATH:+:${PYTHONPATH}}"
exec python3 -m vcfd.packager "$@"
