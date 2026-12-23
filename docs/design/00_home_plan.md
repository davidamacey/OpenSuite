# OpenSuite Home: one inviting page for every app (v0)

Owner request (2026-12-22): one page that lists every app with what it does, its address, a live up/down light and a
link that opens on the phone. Heimdall (run_heimdall, port 9000) exists but is "not very inviting"; this replaces it.
This is OpenSuite's first shipped piece. The search-and-ask portal (`opensuite-portal.md`) builds on the same repo later
and needs OpenTranscribe and OpenAudio P2 work first.

## Repo

- New code repo `/mnt/nvm/repos/OpenSuite` (this repo, `open-suite`, stays the planning repo). `git init`, branch `main`,
  no remote yet: the owner decides when it goes to GitHub as `davidamacey/OpenSuite`.
- Licence AGPL-3.0, like OpenProcessor, OpenAudio and OpenRingDetector.
- Set up with the `repo-bootstrap` skill from `claude-setup` (pre-commit with ruff, prettier/svelte-check, shellcheck,
  gitleaks, a public-repo scan for private IPs and e-mails, conventional commits). Gates run on every commit.
- Copy this plan to `docs/design/00_home_plan.md` in the new repo.

## What the page shows

- A warm, calm home page: the suite name, a greeting by time of day, a search box that filters apps as you type, and
  cards grouped as **Media and AI** (OpenTranscribe, OpenAudio, OpenSpeakers, OpenProcessor/Cropwright, OpenCutRoom,
  Scarlet), **House** (Hearth, Ring Detector, phone upload), **Docs and tools** (OpenTranscribe docs, Hearth docs site
  link, Heimdall while it stays).
- Each card: icon, name, one line on what it is for (plain words, written for the household), a status light (up, slow,
  down, not installed) with the time of the last check, and an **Open** button. Opening uses the address the visitor
  came in on (the request's host) with the app's port, so it works from a phone on the home network and never puts a
  LAN address in the repo.
- Works at 430 px (phone, one column, big touch targets) and 1440 px (grid). Light and dark follow the system.
- No sign-in for v0: it is a read-only list on the home network. It binds to the host address the owner sets
  (`OPENSUITE_BIND`, default `127.0.0.1`), like Hearth.

## How it works

- `config/apps.example.yaml` (committed) lists every app: id, name, group, description, icon, port, path, health URL
  path, and whether it is expected. `config/apps.yaml` (git-ignored) is the owner's copy; the example has real ports and
  no host names.
- Backend: FastAPI (Python 3.12, Pydantic v2), thin handlers over a service. A background task probes every health URL
  every 30 s with httpx (timeout 3 s, bounded concurrency through one shared AsyncClient with limits) and keeps the last
  result in memory. "Slow" is a success over 1.5 s. Probes go to the host address in `OPENSUITE_PROBE_HOST`
  (default `host.docker.internal` with `extra_hosts: host-gateway`).
- `GET /v1/apps` returns the registry with the last status of each app; `GET /healthz`, `GET /readyz`. OpenAPI is the
  contract; the frontend's types are generated from it (`openapi-typescript`), never hand-written.
- Frontend: SvelteKit 2 + Svelte 5 + TypeScript, adapter-node, `$lib` aliases, Prettier. It polls `/v1/apps` every
  30 s. No component library; small hand-written CSS with custom properties.
- Docker: two images (api, web), multi-stage, `-slim` bases pinned by digest, non-root, healthchecks, json-file log
  rotation, `restart: unless-stopped`. Ports proposed in the portal plan: web 5573, API 5574 (loopback only).
- Hearth integration (done in run_openwebui afterwards, not by this lane): a Family tool `opensuite_apps` that calls
  `/v1/apps` so Hearth can answer "what apps do we have" and "is the ring camera up".

## Checks (all must pass before done)

- pytest: registry loading and validation (bad port, duplicate id), the probe classifying up/slow/down against a fake
  server (respx or a local test server), the API shape, and the host-based link building (IPv4, IPv6, host with port).
- `npm run check`, `npm run build`, Prettier, eslint.
- Playwright (pytest) against the compose stack: the page loads, the search filters, a card shows "down" for an app
  that is stopped, the Open link uses the visitor's host and the app's port; screenshots at 1440 and 430 px saved in
  `docs/screenshots/` and linked from the README.
- Trivy scan of both images: no HIGH or CRITICAL left unexplained.
- Open the page in a real browser (`DISPLAY=:11`) before reporting done.

## Out of scope for v0

Search across apps, Ask, accounts, the Media Index, OpenCutRoom's own integration, Home Assistant (owner: later).

## Sources to read first

FastAPI lifespan and background tasks: <https://fastapi.tiangolo.com/advanced/events/> ; httpx limits and timeouts:
<https://www.python-httpx.org/advanced/resource-limits/> ; SvelteKit adapter-node:
<https://svelte.dev/docs/kit/adapter-node> ; openapi-typescript: <https://openapi-ts.dev/>
