# OpenSuite Home

One page for every app on a home server: what each one is for, whether it answers right now and a
button that opens it, also from a phone.

![The page on a desktop in the evening](docs/screenshots/home-1440.png)

| On a phone | Further down on a phone |
| --- | --- |
| ![Phone view](docs/screenshots/home-430.png) | ![Phone view, scrolled](docs/screenshots/home-430-scrolled.png) |

The background follows the visitor's clock:
[morning](docs/screenshots/home-1440-morning.png),
[day](docs/screenshots/home-1440-day.png),
[evening](docs/screenshots/home-1440.png),
[night](docs/screenshots/home-1440-night.png).

## Run it

Needs Docker with Compose.

```bash
cp .env.example .env    # then edit it
docker compose up -d --build
```

The page is on <http://127.0.0.1:5573>, the API on <http://127.0.0.1:5574> (this server only).

## Settings (`.env`)

| Variable | Default | What it does |
| --- | --- | --- |
| `OPENSUITE_BIND` | `127.0.0.1` | Address the web page listens on. Set the server's home-network address to open it from a phone. |
| `OPENSUITE_PROBE_HOST` | `host.docker.internal` | Address the API checks the apps on. |

Set `OPENSUITE_PROBE_HOST` to the server's home-network IP address when an app listens only on that
address, or when an app refuses unknown host names (OpenAudio's `ALLOWED_HOSTS` accepts IP
addresses). An app that listens only on `127.0.0.1` cannot be checked from a container.

There is no sign-in. The page is a read-only list meant for the home network; do not publish it on
the internet.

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
.venv/bin/pre-commit install --hook-type pre-commit --hook-type pre-merge-commit \
  --hook-type commit-msg --hook-type pre-push

.venv/bin/pytest                      # offline tests
(cd frontend && npm run check && npm run build)
.venv/bin/playwright install chromium # once
scripts/e2e.sh                        # browser tests, contrast checks and screenshots
scripts/scan_images.sh                # Trivy gate on both images
```

The API's OpenAPI contract is in `contracts/openapi.json` and the frontend's types are generated
from it:

```bash
PYTHONPATH=backend .venv/bin/python -m opensuite.export_openapi
(cd frontend && npm run types)
```

`scripts/e2e.sh` starts the real stack and a throw-away stack on port 5593, and removes the
throw-away one when it ends.

The plan this was built from is [docs/design/00_home_plan.md](docs/design/00_home_plan.md). The
page is dark on every system, which replaces the plan's "light and dark follow the system".

## Licence

AGPL-3.0, see [LICENSE](LICENSE) and [NOTICE](NOTICE).
