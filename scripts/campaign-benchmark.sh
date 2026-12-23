#!/usr/bin/env bash
# Guarded CPU vs CPU+GPU campaign harness for the internal-airflow case studies.
#
#   ./scripts/campaign-benchmark.sh plan --study 1
#   ./scripts/campaign-benchmark.sh run --study 1 --backend mock
#   ./scripts/campaign-benchmark.sh run --study 1 --backend docker
#
# Live solves belong on openfoam-gpu. This script does not start instances
# and does not call AWS. CPU-only modes keep GAMG/PBiCG. CPU+GPU swaps in
# the petsc4Foam CUDA dictionaries. VCFD_GPU_MAX_RUNTIME_SEC defaults to 1200.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export VCFD_GPU_MAX_RUNTIME_SEC="${VCFD_GPU_MAX_RUNTIME_SEC:-1200}"
export PETSC_OPTIONS="${PETSC_OPTIONS:--use_gpu_aware_mpi 0}"

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" || $# -eq 0 ]]; then
  sed -n '1,16p' "$0" | sed 's/^# \{0,1\}//'
  echo
  echo "Commands: plan | run-one | run | table | figures"
  exit 2
fi

# Non-interactive SSH often has a minimal PATH. Find uv in the usual install
# locations, then fall back to the repo venv or PYTHONPATH=src.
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

cd "$ROOT"
if command -v uv >/dev/null 2>&1; then
  exec uv run python -m vcfd.campaign "$@"
fi
if [[ -x "$ROOT/.venv/bin/python" ]]; then
  exec "$ROOT/.venv/bin/python" -m vcfd.campaign "$@"
fi
export PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}"
exec python3 -m vcfd.campaign "$@"
