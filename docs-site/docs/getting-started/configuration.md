---
sidebar_position: 3
---

# Configuration

There are three places:

| Place | Holds | Committed |
| --- | --- | --- |
| `.env` | Non-secret settings | no |
| `secrets/` | One file per secret | no |
| `config/apps.yaml` | The apps on the Home page and the ports the Open links use | no |

Every variable is listed in the [configuration reference](../reference/configuration.md). A change
to `.env` takes effect with `docker compose up -d`.

## The list of apps

`config/apps.example.yaml` is used as it is. To change it, copy it to `config/apps.yaml`, edit, and
run `docker compose restart api`. A bad file stops the API at start and the log names the problem.

| Field | Meaning |
| --- | --- |
| `id`, `name`, `group`, `description`, `icon` | What the card shows. |
| `scheme`, `port`, `path` | Where **Open** goes. |
| `host` | Empty by default: **Open** uses the address you typed to reach the page. Set a host name for an app that answers only to certain names. |
| `health`, `health_port` | The path (and port, if not `port`) that answers 2xx when the app works. |
| `tls_verify` | `false` for an app with a self-signed certificate. |
| `open_url` | Optional whole address (`https://name/`) that **Open** and search results use instead of `scheme`, `host` and `port`, for an app [behind a home gate](first-run.md#behind-the-home-gate). Unset: the link is built from the fields above. |
| `health_url` | Optional whole address the server checks instead of `health` on `OPENSUITE_PROBE_HOST`, such as the app's container on a Docker network the API container is on, or the app's published host port. A [home gate](first-run.md#behind-the-home-gate)'s network does not count: the API is not on it. |
| `expected` | `false` shows "Not installed" rather than "Down" while nothing answers. |

Search results open in an app through the same list: the entry's `id` must be `opentranscribe`,
`openaudio`, `openprocessor` or `ring-detector`. A result from an app that is not listed has no
Open link.

## The database folder

The database lives in the Docker named volume `opensuite_pgdata`. To keep it in a folder of your
choice, set `OPENSUITE_DATA_DIR` before the first start to an empty directory that other users may
enter (mode 755). Changing it later starts an empty index; move the data first
([backup and restore](../operations/backup-restore.md)).
