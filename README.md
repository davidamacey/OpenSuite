# OpenSuite

One home page, one search and one place to ask across the media apps on your own server.

Documentation: <https://davidamacey.github.io/OpenSuite/> (source in [`docs-site/`](docs-site/)).

[![License: AGPL v3](https://img.shields.io/badge/License-AGPL%20v3-blue.svg)](LICENSE)

- **Home**: every app, what it is for, whether it answers right now and a button that opens it, also
  from a phone.
- **Search**: find a moment across recordings, sounds, photos and videos, and open the right app at
  that second.
- **Ask**: a question in plain words, answered with numbered citations by Claude (questions and
  matching moments are sent to Anthropic) or by a model on your server.
- **Open WebUI tool**: the same search from a chat.

It reads [OpenTranscribe](docs-site/docs/apps/opentranscribe.md),
[OpenAudio](docs-site/docs/apps/openaudio.md),
[OpenProcessor](docs-site/docs/apps/openprocessor.md) and
[Ring Detector](docs-site/docs/apps/ring-detector.md), and never writes to them.

**Before you connect an app:** there is one household sign-in and no per-person permissions yet.
Everybody who signs in can find everything the reader credentials can see. Keep it on your home
network. See [security](docs-site/docs/architecture/security.md).

![The page on a desktop in the evening](docs/screenshots/home-1440.png)

| On a phone | Further down on a phone |
| --- | --- |
| ![Phone view](docs/screenshots/home-430.png) | ![Phone view, scrolled](docs/screenshots/home-430-scrolled.png) |

The background follows the visitor's clock:
[morning](docs/screenshots/home-1440-morning.png),
[day](docs/screenshots/home-1440-day.png),
[evening](docs/screenshots/home-1440.png),
[night](docs/screenshots/home-1440-night.png).

Search and Ask (sample data from the browser tests):

![Search results with filters](docs/screenshots/portal-results-1440.png)

| An answer with its sources, on a phone | A moment's preview |
| --- | --- |
| ![Ask on a phone](docs/screenshots/portal-ask-430.png) | ![Preview](docs/screenshots/portal-preview-1440.png) |

## Run it

Needs Docker with Compose, Python 3.12, `curl` and `git`, and a Docker network shared with the apps.
[Requirements](docs-site/docs/getting-started/requirements.md),
[install](docs-site/docs/getting-started/install.md) and
[first run](docs-site/docs/getting-started/first-run.md) have the details.

```bash
cp .env.example .env                 # then edit it
python3 -m venv .venv && .venv/bin/pip install -r backend/requirements.txt
scripts/make_secrets.sh              # random secrets, never printed
.venv/bin/python scripts/set_passphrase.py
scripts/fetch_embed_model.sh         # the model folder must exist
docker compose up -d --build
```

The page is on <http://127.0.0.1:5573>, the API on <http://127.0.0.1:5574> (this server only).

## Settings

Non-secret settings are in `.env`, secrets are files in `secrets/`. Every one is listed in the
[configuration reference](docs-site/docs/reference/configuration.md). The two you are most likely to
change:

| Variable | Default | What it does |
| --- | --- | --- |
| `OPENSUITE_BIND` | `127.0.0.1` | Address the web page listens on. Set the server's home-network address to open it from a phone. |
| `ORIGIN` | `http://127.0.0.1:5573` | The address people type. Signing in only works from it. |

Set `OPENSUITE_PROBE_HOST` to the server's home-network IP address when an app listens only on that
address, or when an app refuses unknown host names (OpenAudio's `ALLOWED_HOSTS` accepts IP
addresses). An app that listens only on `127.0.0.1` cannot be checked from a container.

Home needs no sign-in; search and Ask do.

## The list of apps

`config/apps.example.yaml` is used as it is. To change it, copy it to `config/apps.yaml`
(git-ignored), edit, and run `docker compose restart api`. A bad file stops the API at start and
the log names the problem.

| Field | Meaning |
| --- | --- |
| `id`, `name`, `group`, `description`, `icon` | What the card shows. |
| `scheme`, `port`, `path` | Where **Open** goes. |
| `host` | Empty by default: **Open** uses the address you typed to reach the page. Set a host name (no scheme or port) for an app that answers only to certain names, for example one listed in OpenAudio's `ALLOWED_HOSTS`. |
| `health`, `health_port` | The path (and port, if not `port`) that answers 2xx when the app works. |
| `tls_verify` | `false` for an app with a self-signed certificate. |
| `open_url` | Optional whole address **Open** and search results use instead, for an app behind a [home sign-in gate](docs-site/docs/getting-started/first-run.md#behind-the-home-gate). |
| `health_url` | Optional whole address the server checks instead, reachable from OpenSuite's own networks or the app's published host port. |
| `expected` | `false` shows "Not installed" rather than "Down" while nothing answers. |

Each app is checked every 30 seconds with a 3 second limit. **Slow** is an answer that took more
than 1.5 seconds.

## Backgrounds

`frontend/static/backgrounds/` holds `morning`, `day`, `evening` and `night`, each as `.webp` and
`-phone.webp` (used below 900 px). Periods start at 05:00, 11:00, 17:00 and 21:00 of the visitor's
clock. Replace the files and run `docker compose up -d --build web`. If an image cannot be loaded,
a gradient of the same mood shows instead. The browser tests check the text contrast on all of
them.

Background images generated for OpenSuite with OpenAI's image model (Codex CLI), 2026-12-22.

## Develop

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
(cd frontend && npm ci)
(cd docs-site && npm ci)
.venv/bin/pre-commit install --hook-type pre-commit --hook-type pre-merge-commit \
  --hook-type commit-msg --hook-type pre-push

.venv/bin/pytest                      # unit and contract tests
(cd frontend && npm run check && npm run build)
.venv/bin/playwright install chromium # once
scripts/e2e.sh                        # browser tests with fake apps and a fake model
scripts/wave.sh all                   # hooks and every test tier
```

The API's OpenAPI contract is in `contracts/openapi.json`; the frontend's types and the docs' API
page are generated from it:

```bash
PYTHONPATH=backend .venv/bin/python -m opensuite.export_openapi
(cd frontend && npm run types)
.venv/bin/python scripts/docs_reference.py
```

The documentation site is in `docs-site/` (`npm start` to preview). It is published to GitHub Pages
only once the repository variable `DOCS_DEPLOY` is `true`.

The plans this is built from are [docs/design/00_home_plan.md](docs/design/00_home_plan.md) and
[docs/design/01_portal_v1_plan.md](docs/design/01_portal_v1_plan.md). The page is dark on every
system, which replaces the first plan's "light and dark follow the system".

## Licence

AGPL-3.0, see [LICENSE](LICENSE) and [NOTICE](NOTICE).
