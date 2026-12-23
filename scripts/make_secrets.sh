#!/bin/bash
# Create the random secrets of the portal, one file each, mode 600. A file that exists is kept and
# no value is ever printed.
#
#   secrets/           what the containers read (OPENSUITE_SECRETS_DIR changes it)
#   secrets-hearth/    the Open WebUI tool's token, for Hearth; OpenSuite keeps only its SHA-256
#                      (OPENSUITE_HEARTH_SECRETS_DIR changes it)
#
# Not made here: the household passphrase hash (its own script asks for the passphrase) and the
# credentials the apps issue, which only their owners can create. This script only reports whether
# those files are there. It never makes an empty one: an empty secret file stops the service.
#
#   ot_password      the OpenTranscribe reader account
#   op_key_<slug>    one per OpenProcessor library
#   oa_token         optional: OpenAudio has no sign-in today. Add it only when that app issues a
#                    read token: while it is set, previews in the browser are off.
#   ring_read_token  the ring detector's READ_TOKEN, which only reads
#   papers_token     OpenPapers' feed token (make_service_token.py create opensuite, scope suite:feed)
#   llm_api_key      the Anthropic API key that Ask answers with (or a local model server's key)
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
secrets="${OPENSUITE_SECRETS_DIR:-$root/secrets}"
hearth="${OPENSUITE_HEARTH_SECRETS_DIR:-$root/secrets-hearth}"

if [[ "$(id -u)" -eq 0 ]]; then
    echo "make_secrets: run as your own user, not root: the containers read these files as you" >&2
    exit 1
fi

umask 077
mkdir -p "$secrets" "$hearth"
chmod 700 "$secrets" "$hearth"

random_hex() {
    head -c 32 /dev/urandom | od -An -v -tx1 | tr -d ' \n'
}

# Write through a temporary file so that an interrupted run leaves no empty secret behind.
write_secret() {
    local path="$1" value="$2"
    printf '%s\n' "$value" > "$path.new"
    chmod 600 "$path.new"
    mv "$path.new" "$path"
    echo "created ${path#"$root"/}"
}

for name in db_password session_secret cursor_secret web_api_token; do
    if [[ -s "$secrets/$name" ]]; then
        echo "kept    ${secrets#"$root"/}/$name"
    else
        write_secret "$secrets/$name" "$(random_hex)"
    fi
done

if [[ -s "$secrets/tool_token_sha256" ]]; then
    echo "kept    ${secrets#"$root"/}/tool_token_sha256"
else
    [[ -s "$hearth/tool_token" ]] || write_secret "$hearth/tool_token" "$(random_hex)"
    token="$(< "$hearth/tool_token")"
    digest="$(printf '%s' "$token" | sha256sum)"
    write_secret "$secrets/tool_token_sha256" "${digest%% *}"
fi

shopt -s nullglob
for path in "$secrets"/{ot_password,oa_token,ring_read_token,papers_token,llm_api_key} "$secrets"/op_key_*; do
    [[ -f "$path" ]] || continue
    chmod 600 "$path"
    echo "found   ${path#"$root"/} (yours)"
done
for name in ot_password oa_token ring_read_token papers_token llm_api_key; do
    [[ -f "$secrets/$name" ]] || echo "absent  ${secrets#"$root"/}/$name (yours to add, if you need it)"
done

if [[ "$(id -u)" -ne 1000 || "$(id -g)" -ne 1000 ]]; then
    echo "note: add these lines to .env so the containers can read the secrets:"
    echo "OPENSUITE_UID=$(id -u)"
    echo "OPENSUITE_GID=$(id -g)"
fi
