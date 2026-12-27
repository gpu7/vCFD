#!/usr/bin/env bash
# Shared by the project sync scripts. Not the operator entry point.
# Direction is upload (local → S3) or download (S3 → local).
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
REMOTE_PROJECTS="s3://${BUCKET}/projects/"
REMOTE_WORKSPACE="s3://${BUCKET}/workspace/"

# Shared vcfd-projects sync is for approved public demos only. Client working
# files live outside the repository and must never be uploaded here.
workspace_excludes() {
  local excludes=()
  if [[ ! -d "$WORKSPACE" ]]; then
    return
  fi
  local public_names=""
  if command -v uv >/dev/null 2>&1; then
    public_names="$(cd "$ROOT" && uv run python -m vcfd.publication public-workspace-cases 2>/dev/null || true)"
  else
    public_names="$(cd "$ROOT" && python3 -m vcfd.publication public-workspace-cases 2>/dev/null || true)"
  fi
  local name
  for path in "$WORKSPACE"/*; do
    [[ -d "$path" ]] || continue
    name="$(basename "$path")"
    if ! grep -Fxq "$name" <<<"$public_names"; then
      excludes+=(--exclude "${name}/*" --exclude "${name}")
    fi
  done
  printf '%s\n' "${excludes[@]}"
}

if [[ "$DIRECTION" == "upload" ]]; then
  run_sync "$PROJECTS" "$REMOTE_PROJECTS"
  mapfile -t WS_EXCLUDES < <(workspace_excludes)
  if [[ ${#WS_EXCLUDES[@]} -gt 0 && -n "${WS_EXCLUDES[0]:-}" ]]; then
    run_sync_with_excludes() {
      local src="$1"
      local dst="$2"
      shift 2
      local cmd=(aws s3 sync "$src" "$dst" --region "$REGION")
      cmd+=(--exclude ".env" --exclude ".env.*" --exclude "*/.env" --exclude "*/.env.*")
      cmd+=(--exclude "*.pem" --exclude "*.key")
      cmd+=("$@")
      if [[ -n "$PROFILE" ]]; then
        cmd+=(--profile "$PROFILE")
      fi
      if [[ "$DRY_RUN" -eq 1 ]]; then
        printf '%q ' "${cmd[@]}"
        printf '\n'
        return
      fi
      mkdir -p "$src"
      "${cmd[@]}"
    }
    run_sync_with_excludes "$WORKSPACE" "$REMOTE_WORKSPACE" "${WS_EXCLUDES[@]}"
  else
    run_sync "$WORKSPACE" "$REMOTE_WORKSPACE"
  fi
else
  run_sync "$REMOTE_PROJECTS" "$PROJECTS"
  run_sync "$REMOTE_WORKSPACE" "$WORKSPACE"
fi
