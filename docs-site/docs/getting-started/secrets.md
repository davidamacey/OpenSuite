---
sidebar_position: 4
---

# Secrets

A secret is a file in `secrets/`, readable only by you (mode 600). The containers see the folder
read-only as `/run/secrets`; the database gets its password file alone. Nothing prints a value, and
`secrets/` and `secrets-hearth/` are ignored by git.

The list of files is in the [configuration reference](../reference/configuration.md#secret-files).

## Made for you

`scripts/make_secrets.sh` creates the random ones and keeps any that already exist. It also writes
`secrets-hearth/tool_token`, the token you give to the
[Open WebUI tool](../hearth/open-webui-tool.md). OpenSuite itself only keeps its SHA-256.

## Added by you

`ot_password`, `op_key_<slug>` and, only if ever needed, `oa_token` and `llm_api_key`. Type the value
without leaving it in your shell history:

```bash
(umask 077; read -rsp 'Value: ' value; printf '%s' "$value" > secrets/ot_password)
```

Do not leave an empty file behind: a secret file that is empty stops the service with a message that
names it. Delete the file instead. After adding one, run
`docker compose up -d --force-recreate`.

## Ownership

The containers run as `OPENSUITE_UID` and `OPENSUITE_GID` (1000 by default), which must be the
owner of the files. `scripts/make_secrets.sh` prints the two lines for `.env` when yours differ.

## Changing a secret

Replace the file, then `docker compose up -d --force-recreate`. The database password is set when
the database is first created, so a new `db_password` must also be set in Postgres:

```bash
docker compose exec postgres psql -U opensuite -c '\password opensuite'
```

For a new tool token, delete `secrets/tool_token_sha256` and `secrets-hearth/tool_token`, run
`scripts/make_secrets.sh` again and give Hearth the new token.
