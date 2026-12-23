#!/usr/bin/env bash
# Fail the image build unless libpetsc contains sm_75, sm_86, and sm_89 cubins.
set -euo pipefail

LIBDIR="${1:-/opt/petsc/arch-linux-cuda/lib}"
lib="$(ls "$LIBDIR"/libpetsc.so.* | head -n 1)"
if [[ -z "$lib" || ! -f "$lib" ]]; then
  echo "libpetsc was not found in $LIBDIR" >&2
  exit 1
fi

dump="$(cuobjdump -lelf "$lib")"
echo "$dump"
for arch in sm_75 sm_86 sm_89; do
  if ! grep -q "$arch" <<<"$dump"; then
    echo "libpetsc is missing $arch cubins: $lib" >&2
    exit 1
  fi
done
echo "libpetsc contains sm_75, sm_86, and sm_89."
