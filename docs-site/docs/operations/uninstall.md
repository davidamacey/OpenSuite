---
sidebar_position: 5
---

# Uninstall

This removes OpenSuite and its search index. The connected apps and their media are not touched.
[Back up](backup-restore.md) `.env`, `config/apps.yaml`, `secrets/` and `secrets-hearth/` first if
you may come back.

In the OpenSuite folder:

```bash
docker compose down -v --remove-orphans
```

`-v` deletes the database volume `opensuite_pgdata`. Then remove the images, whichever you used:

```bash
docker image rm opensuite-api:dev opensuite-web:dev opensuite-postgres:dev
docker image rm davidamacey/opensuite-api davidamacey/opensuite-web davidamacey/opensuite-postgres
```

A published image is removed per tag: add `:0.1.0`, or whatever `IMAGE_TAG` was.

Delete what is left by hand:

- The OpenSuite folder, with your settings and secrets.
- The embedding model folder (`OPENSUITE_MODELS_DIR`), if nothing else uses it.
- The database folder, if you set `OPENSUITE_DATA_DIR`. Postgres owns its files, so this needs
  administrator rights.

The shared Docker network is not OpenSuite's and stays.

## Take back the access you gave

- Delete the reader account in OpenTranscribe.
- Revoke each API key in OpenProcessor.
- Remove the [Open WebUI tool](../hearth/open-webui-tool.md) from Open WebUI.
