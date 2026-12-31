#!/usr/bin/env bash
# Serve the static web/ case-study site on localhost for Brave or another browser.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
PORT="${PORT:-8080}"
echo "Preview the vCFD case-study site in Brave:"
echo "  http://127.0.0.1:${PORT}/"
echo "  http://127.0.0.1:${PORT}/cases/laminar-pipe-flow-case2/"
echo "  http://127.0.0.1:${PORT}/cases/laminar-pipe-flow-case2-3d/"
echo "  http://127.0.0.1:${PORT}/cases/branching-airway-3d/"
echo "  http://127.0.0.1:${PORT}/cases/inhaler-passage-3d/"
echo "  http://127.0.0.1:${PORT}/cases/inhaler-passage-3d-pimple/"
echo "  http://127.0.0.1:${PORT}/cases/laminar-elbow-90-3d/"
echo "Stop with Ctrl+C."
exec python3 -m http.server -d web "${PORT:-8080}" --bind 127.0.0.1
