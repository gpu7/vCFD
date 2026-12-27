#!/usr/bin/env bash
# Shared by the project sync scripts. Not the operator entry point.
# Direction is upload (local → S3) or download (S3 → local).
# Shared vcfd-projects sync is public-only in both directions and fails closed.
# Does not remove files on either side. Does not read deploy/aws/out/latest.env.
set -euo pipefail

DIRECTION="${1:-}"
shift || true

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BUCKET="${VCFD_PROJECTS_BUCKET:-vcfd-projects}"
REGION="${AWS_REGION:-us-east-1}"
PROFILE="${AWS_PROFILE:-}"
DRY_RUN=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --profile)
      PROFILE="${2:-}"
      if [[ -z "$PROFILE" ]]; then
        echo "Missing profile name after --profile" >&2
        exit 1
      fi
      shift 2
      ;;
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help)
      echo "Usage: sync-projects-common.sh upload|download [--dry-run] [--profile NAME]"
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 1
      ;;
  esac
done

if [[ "$DIRECTION" != "upload" && "$DIRECTION" != "download" ]]; then
  echo "Direction must be upload or download." >&2
  exit 1
fi

python_cmd() {
  if [[ -x "$ROOT/.venv/bin/python" ]]; then
    "$ROOT/.venv/bin/python" "$@"
  elif command -v uv >/dev/null 2>&1; then
    (cd "$ROOT" && uv run python "$@")
  else
    python3 "$@"
  fi
}

require_names() {
  local command="$1"
  local output
  if ! output="$(python_cmd -m vcfd.publication "$command")"; then
    echo "Shared S3 sync failed closed: could not list approved public $command." >&2
    return 1
  fi
  printf '%s\n' "$output"
}

# bash 3.2 compatible name reader.
append_names() {
  local dest="$1"
  local text="$2"
  local line
  while IFS= read -r line || [[ -n "$line" ]]; do
    [[ -n "$line" ]] || continue
    if [[ "$dest" == "PUBLIC_PROJECTS" ]]; then
      PUBLIC_PROJECTS[${#PUBLIC_PROJECTS[@]}]="$line"
    else
      PUBLIC_CASES[${#PUBLIC_CASES[@]}]="$line"
    fi
  done <<EOF
$text
EOF
}

run_sync() {
  local src="$1"
  local dst="$2"
  local cmd=(aws s3 sync "$src" "$dst" --region "$REGION")
  cmd+=(--exclude ".env" --exclude ".env.*" --exclude "*/.env" --exclude "*/.env.*")
  cmd+=(--exclude "*.pem" --exclude "*.key")
  if [[ -n "$PROFILE" ]]; then
    cmd+=(--profile "$PROFILE")
  fi
  if [[ "$DRY_RUN" -eq 1 ]]; then
    printf '%q ' "${cmd[@]}"
    printf '\n'
    return
  fi
  if [[ "$src" != s3://* ]]; then
    mkdir -p "$src"
  fi
  if [[ "$dst" != s3://* ]]; then
    mkdir -p "$dst"
  fi
  "${cmd[@]}"
}

PROJECTS="$ROOT/cases/projects"
WORKSPACE="$ROOT/cases/workspace"
REMOTE_PROJECTS="s3://${BUCKET}/projects"
REMOTE_WORKSPACE="s3://${BUCKET}/workspace"

if ! PROJECT_TEXT="$(require_names public-projects)"; then
  exit 1
fi
PUBLIC_PROJECTS=()
append_names PUBLIC_PROJECTS "$PROJECT_TEXT"
if [[ ${#PUBLIC_PROJECTS[@]} -eq 0 || -z "${PUBLIC_PROJECTS[0]:-}" ]]; then
  echo "Shared S3 sync failed closed: no approved public projects." >&2
  exit 1
fi

if [[ "$DIRECTION" == "upload" ]]; then
  for extra in README.md .gitignore; do
    if [[ -f "$PROJECTS/$extra" ]]; then
      run_sync "$PROJECTS/$extra" "$REMOTE_PROJECTS/$extra"
    fi
  done
  for name in "${PUBLIC_PROJECTS[@]}"; do
    [[ -n "$name" ]] || continue
    if [[ -d "$PROJECTS/$name" ]]; then
      run_sync "$PROJECTS/$name" "$REMOTE_PROJECTS/$name/"
    fi
  done
  if ! CASE_TEXT="$(require_names public-workspace-cases)"; then
    exit 1
  fi
  PUBLIC_CASES=()
  append_names PUBLIC_CASES "$CASE_TEXT"
  for name in "${PUBLIC_CASES[@]}"; do
    [[ -n "$name" ]] || continue
    if [[ -d "$WORKSPACE/$name" ]]; then
      run_sync "$WORKSPACE/$name" "$REMOTE_WORKSPACE/$name/"
    fi
  done
else
  for extra in README.md .gitignore; do
    run_sync "$REMOTE_PROJECTS/$extra" "$PROJECTS/$extra"
  done
  for name in "${PUBLIC_PROJECTS[@]}"; do
    [[ -n "$name" ]] || continue
    run_sync "$REMOTE_PROJECTS/$name/" "$PROJECTS/$name"
  done
  TMP_WORKSPACE="$(mktemp -d)"
  cleanup() { rm -rf "$TMP_WORKSPACE"; }
  trap cleanup EXIT
  run_sync "$REMOTE_WORKSPACE/" "$TMP_WORKSPACE"
  if [[ "$DRY_RUN" -eq 1 ]]; then
    echo "filter-downloaded-workspace --source $TMP_WORKSPACE --dest $WORKSPACE"
  else
    python_cmd -m vcfd.publication filter-downloaded-workspace \
      --source "$TMP_WORKSPACE" --dest "$WORKSPACE" >/dev/null
  fi
fi
