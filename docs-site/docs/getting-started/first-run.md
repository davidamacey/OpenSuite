---
sidebar_position: 2
---

# First run

Do these once, in order.

## 1. Create the secrets

```bash
scripts/make_secrets.sh
.venv/bin/python scripts/set_passphrase.py
```

The first script writes the random secrets. The second asks for the household passphrase and keeps
only its hash (10 characters or more). [Secrets](secrets.md) lists every file.

Ask uses Claude Haiku by default: put an Anthropic API key in `secrets/llm_api_key` (create it in
the Claude Console, [platform.claude.com](https://platform.claude.com)). To use a local model instead
set `OPENSUITE_LLM_PROVIDER=openai` and `OPENSUITE_LLM_URL`/`OPENSUITE_LLM_MODEL`.

```bash
(umask 077 && cat > secrets/llm_api_key)   # paste the key, press Enter, then Ctrl-D
```

With Claude, questions and the matching moments are sent to Anthropic
([what leaves your server](../architecture/security.md#what-leaves-your-server)). Without a key,
everything else works and Ask shows the matching moments only.

## 2. Fetch the embedding model

```bash
scripts/fetch_embed_model.sh
```

It downloads one pinned revision into the models folder and checks every file against the published
checksums. It needs `curl`, `git` and `sha256sum`, and the folder must already exist: the script does
not create it, so that an unmounted share is not filled up by mistake.

The script does not read `.env`. If you changed the folder, pass it on:

```bash
OPENSUITE_MODELS_DIR=/path/to/models scripts/fetch_embed_model.sh
```

Nothing is downloaded when the containers start. The API and the worker read the folder read-only,
and the containers do not start while it is missing.

## 3. Connect the apps

Each app has its own page, because each needs something different:

- [OpenTranscribe](../apps/opentranscribe.md): a reader account that people share recordings with.
- [OpenProcessor](../apps/openprocessor.md): a read-only key per library, made by its owner.
- [OpenAudio](../apps/openaudio.md): nothing today, but read its security note.
- [Ring Detector](../apps/ring-detector.md): copy the ring detector's read token into
  `secrets/ring_read_token`.

Leave an app out with `OPENSUITE_ENABLED_PRODUCERS`. OpenTranscribe is also left out while no
`OPENSUITE_OT_USERNAME` is set, OpenProcessor while no library is listed, and Ring Detector while
`secrets/ring_read_token` is missing.

### No password at home

To let anyone who can reach the page search without signing in, skip the passphrase and put this in
`docker-compose.override.yaml` (git-ignored; Compose reads it with the main file):

```yaml
services:
  api:
    environment:
      OPENSUITE_REQUIRE_SIGNIN: "false"
  web:
    environment:
      OPENSUITE_REQUIRE_SIGNIN: "false"
```

Do this only on a network you trust: everything indexed is then open to every device on it.

## 4. Set the address

To open OpenSuite from a phone, set both lines in `.env` to the server's home-network address:

```text
OPENSUITE_BIND=SERVER_ADDRESS
ORIGIN=http://SERVER_ADDRESS:5573
```

Signing in only works from the address in `ORIGIN`.

## 5. Start

```bash
docker compose up -d --build
docker compose ps
```

`migrate` runs once, creates the database tables and exits. Open the page, sign in and look at the
**Status** page: it shows each account's last synchronisation. The first pass over a large library
takes hours; search finds what is already indexed.
