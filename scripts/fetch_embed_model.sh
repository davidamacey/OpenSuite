#!/bin/bash
# Fetch the pinned embedding model into the model folder, once, and verify every file.
#
#   scripts/fetch_embed_model.sh
#
# Files land in $OPENSUITE_MODELS_DIR/bge-small-en-v1.5/<commit>/ (default folder:
# /mnt/nas/ai/models/opensuite, which must exist) and their sha256 sums in <commit>.sha256 beside
# it. Each file is compared with the hash Hugging Face publishes for that commit: the sha256 of an
# LFS file, else the git blob id. A file already there and correct is not fetched again. Nothing
# downloads when a container starts.
set -euo pipefail

REPO="Qdrant/bge-small-en-v1.5-onnx-Q"
REVISION="aa8f8b060edb00e03bfdd08813a2949946c8ba55"
# file, kind of hash, hash
FILES=(
    "config.json git 0d7726d0cdccb62ee17c03bd1595cff07199b8f8"
    "model_optimized.onnx sha256 51f1bd0addd6e859e42c2c8021a5e5461385bb676a649f4b269aa445449f2431"
    "special_tokens_map.json git 9bbecc17cabbcbd3112c14d6982b51403b264bfa"
    "tokenizer.json git 688882a79f44442ddc1f60d70334a7ff5df0fb47"
    "tokenizer_config.json git 75305659f7795d4549f0e23688b52fa20a32f925"
)

models_dir="${OPENSUITE_MODELS_DIR:-/mnt/nas/ai/models/opensuite}"
model_dir="$models_dir/bge-small-en-v1.5"
dest="$model_dir/$REVISION"

for tool in curl git sha256sum; do
    command -v "$tool" > /dev/null || {
        echo "$tool is missing" >&2
        exit 1
    }
done
# Not created here: an unmounted share would otherwise fill the disk under its mount point.
[[ -d "$models_dir" ]] || {
    echo "the model folder $models_dir does not exist: create it first" >&2
    exit 1
}

matches() {
    local file="$1" kind="$2" expected="$3" got
    if [[ "$kind" == sha256 ]]; then
        got="$(sha256sum < "$file")"
        got="${got%% *}"
    else
        got="$(git hash-object --no-filters "$file")"
    fi
    [[ "$got" == "$expected" ]]
}

mkdir -p "$dest"
part=""
trap '[[ -z "$part" ]] || rm -f "$part"' EXIT

names=()
for entry in "${FILES[@]}"; do
    read -r name kind hash <<< "$entry"
    names+=("$name")
    if [[ -f "$dest/$name" ]] && matches "$dest/$name" "$kind" "$hash"; then
        echo "have   $name"
        continue
    fi
    echo "fetch  $name"
    part="$dest/$name.part"
    curl --fail --silent --show-error --location --retry 3 --connect-timeout 10 --max-time 900 \
        -o "$part" "https://huggingface.co/$REPO/resolve/$REVISION/$name"
    matches "$part" "$kind" "$hash" || {
        echo "checksum mismatch: $name of $REPO at $REVISION" >&2
        exit 1
    }
    mv "$part" "$dest/$name"
    part=""
done

(cd "$dest" && sha256sum "${names[@]}") > "$model_dir/$REVISION.sha256"
echo "ok     $dest verified"
