#!/usr/bin/env bash
# Install vCFD pre-commit and pre-push hooks.
# Refuses to overwrite a hook that this installer did not write.
# Compatible with macOS default bash 3.2.
#
#   ./scripts/install-git-hooks.sh
set -euo pipefail

ROOT="${VCFD_HOOK_ROOT:-$(cd "$(dirname "$0")/.." && pwd)}"
MARKER="vcfd-repo-guard"

if ! git -C "$ROOT" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  echo "Run this installer from a vCFD git checkout." >&2
  exit 1
fi

HOOKS_PATH="$(git -C "$ROOT" config --get core.hooksPath || true)"
GIT_HOOKS_DIR="$(git -C "$ROOT" rev-parse --git-path hooks)"
case "$GIT_HOOKS_DIR" in
  /*) ;;
  *) GIT_HOOKS_DIR="${ROOT}/${GIT_HOOKS_DIR}" ;;
esac

if [[ -n "$HOOKS_PATH" ]]; then
  echo "core.hooksPath is set to '${HOOKS_PATH}'." >&2
  echo "Refusing to install into .git/hooks while another hooks path is active." >&2
  echo "Unset core.hooksPath, or copy scripts/git-hooks/* into that directory yourself." >&2
  exit 1
fi

mkdir -p "$GIT_HOOKS_DIR"

install_hook() {
  name="$1"
  src="${ROOT}/scripts/git-hooks/${name}"
  dest="${GIT_HOOKS_DIR}/${name}"
  if [[ ! -f "$src" ]]; then
    echo "Missing hook source ${src}." >&2
    exit 1
  fi
  if [[ -e "$dest" ]]; then
    if grep -q "$MARKER" "$dest"; then
      :
    else
      echo "Refusing to overwrite existing hook ${dest}." >&2
      echo "Move or merge that hook, then run this installer again." >&2
      exit 1
    fi
  fi
  cp "$src" "$dest"
  chmod +x "$dest"
  echo "Installed ${name}."
}

install_hook pre-commit
install_hook pre-push
echo "Git hooks are enabled for this checkout."
echo "Re-run this installer after pulling hook changes so .git/hooks picks them up."
