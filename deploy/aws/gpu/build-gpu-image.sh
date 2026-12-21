#!/usr/bin/env bash
# Build the vCFD CUDA OpenFOAM image. Does not push unless --push is set.
#
#   ./deploy/aws/gpu/build-gpu-image.sh --dry-run
#   ./deploy/aws/gpu/build-gpu-image.sh --build
#   VCFD_GPU_IMAGE_REPO=registry.example/vcfd-openfoam-cuda:v2506 \
#     ./deploy/aws/gpu/build-gpu-image.sh --push
#
# No arguments exits 2. --dry-run prints docker build and does not run it.
# --push pushes only to VCFD_GPU_IMAGE_REPO. A local --build never pushes.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
cd "$ROOT"
CONTEXT="$ROOT/deploy/aws/gpu"
DOCKERFILE="$CONTEXT/Dockerfile.openfoam-cuda"
TAG="${VCFD_OPENFOAM_GPU_IMAGE:-vcfd-openfoam-cuda:v2506}"
DRY=0
BUILD=0
PUSH=0

usage() {
  sed -n '1,16p' "$0" | sed 's/^# \{0,1\}//'
  exit 2
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run) DRY=1; shift ;;
    --build) BUILD=1; shift ;;
    --push) PUSH=1; shift ;;
    --tag) TAG="$2"; shift 2 ;;
    -h|--help) usage ;;
    *) echo "Unknown arg: $1" >&2; usage ;;
  esac
done

if [[ ! -f "$DOCKERFILE" ]]; then
  echo "Missing ${DOCKERFILE}." >&2
  exit 1
fi

# buildx --load puts the image in the local engine so --push can docker tag it.
# A missing docker binary still prints the legacy command and exits 0.
if docker buildx version >/dev/null 2>&1; then
  BUILD_CMD=(docker buildx build --load -f "$DOCKERFILE" -t "$TAG" "$CONTEXT")
  export DOCKER_BUILDKIT=1
else
  BUILD_CMD=(docker build -f "$DOCKERFILE" -t "$TAG" "$CONTEXT")
  echo "buildx is not installed. On Ubuntu: sudo apt-get install -y docker-buildx-plugin || sudo apt-get install -y docker-buildx" >&2
fi

if [[ "$DRY" -eq 1 ]]; then
  if [[ "${DOCKER_BUILDKIT:-}" == "1" ]]; then
    printf '%q ' DOCKER_BUILDKIT=1 "${BUILD_CMD[@]}"
  else
    printf '%q ' "${BUILD_CMD[@]}"
  fi
  echo
  echo "Dry run. docker build was not executed. Nothing was pushed."
  exit 0
fi

if [[ "$BUILD" -ne 1 && "$PUSH" -ne 1 ]]; then
  echo "Pass --dry-run to print the build, --build to build locally, or --push to push." >&2
  echo "The default is to do nothing. A push needs VCFD_GPU_IMAGE_REPO." >&2
  exit 2
fi

if [[ "$BUILD" -eq 1 ]]; then
  "${BUILD_CMD[@]}"
fi

if [[ "$PUSH" -eq 1 ]]; then
  if [[ -z "${VCFD_GPU_IMAGE_REPO:-}" ]]; then
    echo "Refusing to push. Set VCFD_GPU_IMAGE_REPO to the ECR or GHCR tag." >&2
    exit 2
  fi
  docker tag "$TAG" "$VCFD_GPU_IMAGE_REPO"
  docker push "$VCFD_GPU_IMAGE_REPO"
fi
