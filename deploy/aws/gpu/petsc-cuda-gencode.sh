#!/usr/bin/env bash
# Rewrite PETSc CUDA flags so nvcc keeps sm_75, sm_86, and sm_89.
# PETSc --with-cuda-arch=75,86,89 emits repeated -arch=sm_XX. nvcc keeps
# only the last -arch, which left the T4 library as sm_89 only.
set -euo pipefail

VARS="${1:-/opt/petsc/arch-linux-cuda/lib/petsc/conf/petscvariables}"
GENCODE="-gencode arch=compute_75,code=sm_75 -gencode arch=compute_86,code=sm_86 -gencode arch=compute_89,code=sm_89"

if [[ ! -f "$VARS" ]]; then
  echo "Missing PETSc variables file: $VARS" >&2
  exit 1
fi

python3 - "$VARS" "$GENCODE" <<'PY'
import re
import sys
from pathlib import Path

path = Path(sys.argv[1])
gencode = sys.argv[2]
text = path.read_text(encoding="utf-8")
updated, count = re.subn(r"-arch=sm_[0-9]+(?:[ \t]+-arch=sm_[0-9]+)*", gencode, text)
if count < 1:
    raise SystemExit("PETSc variables did not contain -arch=sm_ CUDA flags.")
if "-arch=sm_" in updated:
    raise SystemExit("PETSc variables still contain -arch=sm_ after the gencode rewrite.")
path.write_text(updated, encoding="utf-8")
print(f"Rewrote {count} PETSc CUDA arch flag group(s) to -gencode.")
PY
