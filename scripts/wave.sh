#!/bin/bash
# The test wave on a merged tree (docs/design/01_portal_v1_plan.md, section 17). Every step is
# bounded; run one step per background job, or `all`.
#
#   scripts/wave.sh hooks    every hook on all files, commit and push stages
#   scripts/wave.sh unit     unit and contract tests
#   scripts/wave.sh db       database tests, query plans and the search benchmark
#   scripts/wave.sh platform the shared database server: isolation, provision, check and backups
#   scripts/wave.sh images   build the images and pass them through the Trivy gate
#   scripts/wave.sh e2e      browser tests with fake producers and a fake model
#   scripts/wave.sh live     start the real stack and compare the producers' answers (needs secrets)
#   scripts/wave.sh all      every step but `live`; a failed step does not stop the others. When the
#                            images step built them, e2e reuses those images (scripts/e2e.sh)
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$root"

step_hooks() {
    timeout 1800 .venv/bin/pre-commit run --all-files --show-diff-on-failure
    timeout 1800 .venv/bin/pre-commit run --all-files --hook-stage pre-push --show-diff-on-failure
}

step_unit() {
    timeout 900 .venv/bin/pytest tests/unit tests/contract platform/gpu-lease -v
    (cd frontend && timeout 600 npm test)
}

# In a subshell: its variables and its trap end with it.
step_db() (
    trap 'scripts/db_stack.sh down' EXIT
    scripts/db_stack.sh up > /dev/null
    eval "$(scripts/db_stack.sh env)"
    timeout 1800 .venv/bin/pytest tests/db -v -m db
    timeout 3600 systemd-run --user --scope --quiet -p MemoryMax=16G \
        nice -n 19 .venv/bin/python scripts/bench_search.py --items 1000000
)

step_platform() {
    timeout 3600 .venv/bin/pytest tests/platform -v -m platform
}

# Returns 3 when the build failed, 1 when an image did not pass the gate.
step_images() {
    local image status=0
    timeout 3600 docker compose build || return 3
    timeout 3600 docker compose --env-file /dev/null -f platform/compose.yaml build || return 3
    # Other projects scan on this host too: an in-memory scan cache does not wait for their lock.
    export TRIVY_CACHE_BACKEND="${TRIVY_CACHE_BACKEND:-memory}"
    for image in opensuite-api:dev opensuite-web:dev opensuite-postgres:dev; do
        echo "== $image"
        timeout 900 scripts/release/trivy_gate.sh image "$image" || status=1
    done
    echo "== opensuite-postgres:18"
    timeout 900 scripts/release/trivy_gate.sh --allowlist platform/trivy-allowlist.txt \
        image opensuite-postgres:18 || status=1
    return "$status"
}

step_e2e() {
    timeout 3600 scripts/e2e.sh
}

step_live() {
    local checker=scripts/check_producers_live.py
    if [[ ! -f "$checker" ]]; then
        echo "wave: $checker does not exist; the producers cannot be compared" >&2
        return 1
    fi
    timeout 900 docker compose up -d --build --wait --wait-timeout 600
    timeout 600 docker compose exec -T worker python - < "$checker"
}

case "${1:-}" in
    hooks | unit | db | platform | images | e2e | live)
        "step_$1"
        ;;
    all)
        failed=()
        unset OPENSUITE_E2E_PREBUILT
        for name in hooks unit db platform images e2e; do
            echo "=== wave: $name"
            # A child process, so that `set -e` still stops a step at its first failure.
            status=0
            "$root/scripts/wave.sh" "$name" || status=$?
            [[ "$status" -eq 0 ]] || failed+=("$name")
            # Built, even if the gate then failed: e2e tests the images the gate saw. After a failed
            # build the flag stays unset, so that e2e never runs on images of an earlier run.
            if [[ "$name" == images && "$status" -le 1 ]]; then
                export OPENSUITE_E2E_PREBUILT=1
            fi
        done
        if [[ ${#failed[@]} -gt 0 ]]; then
            echo "wave: failed: ${failed[*]}" >&2
            exit 1
        fi
        echo "wave: every step passed"
        ;;
    *)
        echo "usage: scripts/wave.sh hooks|unit|db|platform|images|e2e|live|all" >&2
        exit 2
        ;;
esac
