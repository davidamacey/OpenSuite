#!/bin/bash
# Fail on HIGH and CRITICAL vulnerabilities in both built images (allowlist in scripts/release/).
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$root"

# Other projects scan on this host too: an in-memory scan cache does not wait for their lock.
export TRIVY_CACHE_BACKEND="${TRIVY_CACHE_BACKEND:-memory}"

status=0
for image in opensuite-api:dev opensuite-web:dev; do
    echo "== $image"
    scripts/release/trivy_gate.sh image "$image" || status=1
done
exit "$status"
