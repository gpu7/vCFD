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

if [[ "$DIRECTION" == "upload" ]]; then
  run_sync "$PROJECTS" "$REMOTE_PROJECTS"
  run_sync "$WORKSPACE" "$REMOTE_WORKSPACE"
else
  run_sync "$REMOTE_PROJECTS" "$PROJECTS"
  run_sync "$REMOTE_WORKSPACE" "$WORKSPACE"
fi
