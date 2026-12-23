#!/bin/bash
# Build the three images, pass each through the Trivy gate and push them to Docker Hub. Nothing is
# pushed unless every image passes. See docs-site/docs/development/releasing.md.
#
# usage: scripts/release/build_push.sh [--no-push] [--version=X.Y.Z]
#   --no-push          build and scan only
#   --version=X.Y.Z    version tag, besides :latest (default: the VERSION file)
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/../.."

repository=davidamacey
push=true
version="$(< VERSION)"
while (($# > 0)); do
    case "$1" in
        --no-push) push=false ;;
        --version=*) version="${1#*=}" ;;
        *)
            echo "usage: scripts/release/build_push.sh [--no-push] [--version=X.Y.Z]" >&2
            exit 2
            ;;
    esac
    shift
done

tags=()
for entry in api:backend web:frontend postgres:docker/postgres; do
    image="$repository/opensuite-${entry%%:*}"
    echo "== $image:$version"
    # amd64 only: docker/postgres installs an amd64 package.
    timeout 3600 docker build --platform linux/amd64 --build-arg "VERSION=$version" \
        --tag "$image:$version" --tag "$image:latest" "${entry#*:}"
    timeout 900 scripts/release/trivy_gate.sh image "$image:$version"
    tags+=("$image:$version" "$image:latest")
done

if [[ "$push" != true ]]; then
    echo "built and scanned: ${tags[*]}"
    exit 0
fi
for tag in "${tags[@]}"; do
    timeout 3600 docker push "$tag"
done
echo "pushed: ${tags[*]}"
