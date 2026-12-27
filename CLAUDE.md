# CLAUDE.md

OpenSuite Home: one page that lists the self-hosted apps on a home server, with a live status and an
Open link. This repo will be public: no LAN addresses, host names, e-mails or credentials in any
tracked file (`scripts/hooks/public_repo_scan.py` checks). The owner's values live in the
git-ignored `.env` and `config/apps.yaml`.

Open work after the 0.1.0 release is listed in `docs/design/handoff_2026-12-23.md`; read it
first.

## Layout

| Path | What |
| --- | --- |
| `backend/opensuite/` | FastAPI API: `registry` (YAML), `prober` (health checks), `links`, `service`, `routes` |
| `frontend/` | SvelteKit 3 + Svelte 5, adapter-node; `src/routes/v1/apps` passes the API on to the browser |
| `platform/` | The suite's optional shared database server (`suite-db.sh`, its own compose project; `backup.sh` is its backup job), and `gpu-lease/`, the tool apps share the cards with |
| `config/apps.example.yaml` | The committed app list: ports and paths only |
| `contracts/openapi.json` | Generated contract; `frontend/src/lib/api/schema.d.ts` is generated from it |
| `tests/unit/` | Offline tests (`.venv/bin/pytest`) |
| `tests/e2e/` | Browser tests with their own throw-away stack (`scripts/e2e.sh`) |

Services: `web` on 5573 (`OPENSUITE_BIND`), `api` on 127.0.0.1:5574; the portal adds `worker`, `maintenance`, `beat`, `migrate`, PostgreSQL 18 with VectorChord and Redis (unpublished). `docker-compose.gate.yaml` (optional) puts `web` (only) on its own gate network `gate_opensuite` behind the home sign-in gate; `web` then requires the gate's `X-Gate-Secret`, and `api` the web server's token or the tool's. No GPU: embeddings run on the CPU, Ask uses Claude Haiku through the Anthropic API (`OPENSUITE_LLM_PROVIDER=openai` keeps a local model).

## Commands

```bash
docker compose up -d --build
.venv/bin/pytest
.venv/bin/pre-commit run --all-files && .venv/bin/pre-commit run --all-files --hook-stage pre-push
scripts/e2e.sh
scripts/scan_images.sh
```

## Rules

- Labels, status words and links are served by the API; the frontend renders them.
- A wire change: edit the Pydantic models, then export the contract and `npm run types` in the same
  commit.
- `scripts/guards/` come from the claude-setup kit. Local changes: `check_parity_ledger.py` passes
  before the first commit (the kit copy crashes without a `HEAD`); the guards are typed for mypy
  (`scripts` is in its `files`); `check_tier_matrix.py` also fails when `scripts/wave.sh` does not
  run a tier's `runs` command. Offer each back to the kit.
- Conventional commits; hooks are never skipped.
