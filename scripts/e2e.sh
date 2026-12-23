#!/bin/bash
# Browser tests on two throw-away stacks; extra arguments go to pytest.
#
#   the portal   docker-compose.yaml + docker-compose.e2e.yaml: the real images with fake producers,
#                a fake model, its own secrets and data (web on 5594, model switch on 5595)
#   Home         tests/e2e/compose.yaml: a stub app behind the Home page (web on 5593)
#
# The owner's stack, .env, secrets and data are not touched. The embedding weights are read from
# OPENSUITE_MODELS_DIR (or its default).
#
# OPENSUITE_E2E_PREBUILT=1 (set by `scripts/wave.sh all` after its images step) uses the api, web and
# postgres images already built from this tree and builds only the fakes. Unset, all are built.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$root"

# Only what is set below reaches the test stack.
for name in $(compgen -e | grep '^OPENSUITE_' || true); do
    case "$name" in
        OPENSUITE_MODELS_DIR | OPENSUITE_E2E_*) ;;
        *) unset "$name" ;;
    esac
done
unset ORIGIN

work="$root/.claude/tmp/e2e"
network=opensuite-e2e-hearth
export OPENSUITE_SECRETS_DIR="$work/secrets"
export OPENSUITE_E2E_CONFIG_DIR="$work/config"
OPENSUITE_UID="$(id -u)"
OPENSUITE_GID="$(id -g)"
export OPENSUITE_UID OPENSUITE_GID

portal=(docker compose --env-file /dev/null -f docker-compose.yaml -f docker-compose.e2e.yaml)
home=(docker compose -f tests/e2e/compose.yaml)

cleanup() {
    status=$?
    if [[ "$status" -ne 0 ]]; then
        "${portal[@]}" ps -a || true
        "${portal[@]}" logs --tail 40 migrate api worker web || true
    fi
    "${home[@]}" down --remove-orphans > /dev/null 2>&1 || true
    "${portal[@]}" down --remove-orphans > /dev/null 2>&1 || true
    docker network rm "$network" > /dev/null 2>&1 || true
    rm -rf "$work"
    exit "$status"
}
trap cleanup EXIT

models="${OPENSUITE_MODELS_DIR:-/mnt/nas/ai/models/opensuite}"
if [[ ! -d "$models/bge-small-en-v1.5" ]]; then
    echo "e2e: no embedding weights in $models: run scripts/fetch_embed_model.sh" >&2
    exit 1
fi

rm -rf "$work"
mkdir -p "$OPENSUITE_E2E_CONFIG_DIR"
cp config/apps.example.yaml "$OPENSUITE_E2E_CONFIG_DIR/"

# Secrets that live as long as this run.
OPENSUITE_HEARTH_SECRETS_DIR="$work/hearth" scripts/make_secrets.sh > /dev/null
passphrase="e2e-$(head -c 12 /dev/urandom | od -An -v -tx1 | tr -d ' \n')"
(
    umask 077
    printf '%s' "$passphrase" \
        | .venv/bin/python -c 'import sys, argon2; print(argon2.PasswordHasher().hash(sys.stdin.read()))' \
            > "$OPENSUITE_SECRETS_DIR/household_passphrase_argon2"
    echo "e2e-password" > "$OPENSUITE_SECRETS_DIR/ot_password"
    printf 'op_e2efake0_%064d\n' 0 > "$OPENSUITE_SECRETS_DIR/op_key_family"
)

docker network inspect "$network" > /dev/null 2>&1 || docker network create "$network" > /dev/null

# The fakes are built on top of the API image, so that one comes first.
if [[ "${OPENSUITE_E2E_PREBUILT:-}" != 1 ]]; then
    timeout 1800 "${portal[@]}" build api web postgres
fi
timeout 900 "${portal[@]}" build fake-llm
timeout 900 "${portal[@]}" up -d --wait --wait-timeout 600
timeout 300 "${home[@]}" up -d --wait --wait-timeout 120

export OPENSUITE_E2E_REAL_URL=http://127.0.0.1:5594
export OPENSUITE_E2E_PORTAL_URL=http://127.0.0.1:5594
export OPENSUITE_E2E_LLM_CONTROL_URL=http://127.0.0.1:5595
export OPENSUITE_E2E_PASSPHRASE="$passphrase"
.venv/bin/pytest tests/e2e -m e2e "$@"
