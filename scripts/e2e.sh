#!/bin/bash
# Browser tests: bring up the real stack and a throw-away test stack, run Playwright, remove the
# test stack. Extra arguments go to pytest.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$root"
test_compose=(docker compose -f tests/e2e/compose.yaml)

cleanup() {
    "${test_compose[@]}" down --remove-orphans > /dev/null 2>&1 || true
}
trap cleanup EXIT

docker compose up -d --build --wait --wait-timeout 180
"${test_compose[@]}" up -d --wait --wait-timeout 120
.venv/bin/pytest tests/e2e -m e2e "$@"
