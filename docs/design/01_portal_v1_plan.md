# Plan: OpenSuite portal v1 (search and ask across the apps, on their current APIs)

Written 2026-12-22 for tonight and overnight. Owner decision (2026-12-22): build the full search-and-ask portal now,
without waiting for the producers' P2 work (OpenAudio: not before mid-January). v1 reads each producer's **current**
API through one read-only adapter per producer, behind the internal contract that P2's Media Index fills natively later.

Supersedes the v0 scope of `opensuite-portal.md` (plans repo) (design kept: FastAPI, Postgres 18 +
VectorChord, Celery, SvelteKit, UI 5573 / API 5574, Ask through Glimmer, Open WebUI tool). Home:
`opensuite-home.md` (plans repo), built in the code repo `/mnt/nvm/repos/OpenSuite`. Architecture:
`architecture.md` (plans repo) §3-5. Copy this file to `/mnt/nvm/repos/OpenSuite/docs/design/01_portal_v1_plan.md`
in wave 0. Marks: **[R]** recommendation, **[D]** owner decision, **UNVERIFIED** checked by the lane named.

Producer facts were read from source on 2026-12-22 (nothing run): OpenTranscribe `transcribe-app` `release/v0.7.0`
`faa65767ef`; OpenAudio `main` `a174dc7`; OpenProcessor `main` `b13e967287`; Hearth `run_openwebui`.

## 1. Scope

| In v1 | Waits for P2 (or later) |
| --- | --- |
| Three producers on their current APIs: OpenTranscribe (segments, speakers, summaries, titles), OpenAudio (annotations: events, labels, emotion, transcript, captions), OpenProcessor (photo and video faces, objects, OCR, captions, people) | `suite_asset` (sha256) identity and cross-app dedupe; `asset_holders`; derived-file graph |
| Pull sync per adapter: full enumeration + fingerprint diff + rolling refresh; Celery beat; backoff | `GET /v1/assets/changed?since=`, events, webhooks, deletion feeds |
| Hybrid search: Postgres full text + text vectors (CPU), fused by RRF, merged into moments; bounded live search on OpenAudio (CLAP) and OpenProcessor (image space) for what has no text | Image, voice and face vectors pushed by producers into the index (then live search is removed) |
| Ask: top moments to Glimmer, numbered citations, streamed; works without Glimmer (moments only) | multi-turn ask, chapter summaries, voice-face people linking |
| Pages: Home integration, Results, Moment preview, Ask, Sign-in, Index status | File timeline, People, Collections, drop zone, "send to" |
| Open WebUI tool `opensuite.search_archive` (source in this repo, installed by Hearth) | MCP server |
| Household sign-in [D], one read-only credential per producer, LAN only | per-person visibility (service tokens acting for a person, `service-access.md`); shared sign-in |
| Deep links built from each app's current routes | each app's `/open?asset=&t=` |

**The P2 seam.** Every adapter returns the internal models `AssetRef`, `AssetDoc`, `TrackDoc`, `ItemDoc`, `PersonDoc`
(`backend/opensuite/portal/producers/models.py`), which mirror the Media Index of `architecture.md` §3.3 (tracks of kinds
`transcript|summary|event|emotion|label|caption|ocr|object|face`, items with `start_s`, `end_s`, `text`, `label`,
`confidence`, `origin`, person). When a producer ships P2, one new adapter `media_index.py` reads its Media Index into
the same models and the setting `OPENSUITE_<APP>_MODE` switches from `current` to `media_index`. Nothing else changes.

## 2. Producers: what their current APIs give, and the v1 path

### 2.1 OpenTranscribe (backend `opentranscribe-api:8080` on `run_openwebui_oi_net`, host 127.0.0.1:5174; web 5173)

Paths under `/mnt/nvm/repos/transcribe-app/backend/app/`; routes under `/api`.

- **Auth.** Service tokens `otst_…` (`core/service_scopes.py`: `media:submit|read|delete`) open only
  `GET /api/files/{uuid}`, `/captions`, `/segments`, `/speaker-timeline`, and only for files the service account
  uploaded (`services/access/uuid_helpers.py::get_file_by_uuid_with_permission`; sharing to a service account answers
  409). Listing, search, summary and speakers refuse them (`api/endpoints/auth/service_token_auth.py`). No API keys, no
  `X-Suite-On-Behalf-Of`. **A service token cannot sync the library today.**
- **v1 path [R]:** a dedicated ordinary OT account `opensuite-reader` (not the owner's; MFA off, like Hearth's
  `hearth_transcripts` reader, `run_openwebui/hearth/webui/tools/hearth_transcripts.py::_sign_in`). Each adult shares
  their recordings with it; the adapter lists `ownership=all`. Password in a secret file. Replaced by a service token
  with grants when `service-access-opentranscribe.md` lands. Reading OT's database is **not** planned.
- **List:** `GET /api/files?ownership=all&sort_by=upload_time&cursor=&limit=100` (`api/endpoints/files/listing.py`)
  → `items[]{uuid,title,filename,duration,status,content_type,language,thumbnail_url,upload_time}`, `next_cursor`.
  No `updated_at`/`completed_at` in the response, no `updated_since`.
- **Segments:** `GET /api/files/{uuid}/segments?segment_limit=&segment_cursor=` →
  `start_time,end_time,text,speaker,speaker_label,resolved_speaker_name` (words via `include=words`; not used in v1).
  `redaction_pending` → skip the file this pass.
- **Summary:** `GET /api/files/{uuid}/summary` (session). **Speakers:** `GET /api/speakers?file_uuid=`; profiles
  `GET /api/speaker-profiles/profiles?limit=&cursor=`.
- **Search** `GET /api/search` (hybrid, 30/min per user, `RATE_LIMIT_SEARCH_PER_MINUTE`): **not used** (the local
  index covers transcripts; one shared reader would spend the household's limit).
- **Changes:** none. Soft delete (`deleted_at`) then purge; a trashed file disappears from the list → treated as deleted.
- **Deep link:** `/files/<uuid>?t=<seconds>` (`frontend/src/lib/fileDetail/deepLinks.ts`), `?view=summary`.
- **Media:** `GET /api/files/{uuid}/stream-url?media_type=audio|video|thumbnail` → signed URL (media 6 h, thumbnail
  15 min) usable without a header. Whether that URL plays from a LAN browser through port 5173 is **UNVERIFIED (L1)**;
  if not, the preview shows the transcript and the Open link only.

### 2.2 OpenAudio (backend 0.0.0.0:5474, web 5473)

Paths under `/mnt/nvm/repos/OpenAudio/backend/app/`.

- **Auth: none.** `/api/v1/*` is open, writes and deletes included (`api/app.py`, `api/deps.py`); only `/v1/*` checks
  `API_TOKEN` when set. Backend binds `0.0.0.0` by default (`docker-compose.yml`, `API_BIND_ADDRESS`). **Security flag
  for the owner and the OpenAudio agent** (§13 mail). v1 reads with no credential and enforces GET-only itself (§5.2).
- **List:** `GET /api/v1/recordings?cursor=&limit=200` (`api/routes/recordings.py`) → `{items[]{id,name,duration_s,
  created_at,updated_at,status,analyses,…},next_cursor}`, newest `created_at` first. `source_sha256` is stored but not
  listed.
- **Items:** `GET /api/v1/recordings/{id}/annotations?layer=&cursor=&limit=` (`api/routes/labels.py`) →
  `id,layer,source,start_s,end_s,label,confidence,model_key,speaker_id,attrs,edited_at`; layers speech, speaker,
  overlap, event, emotion, transcript, label, language, caption, synthetic. Reruns delete and recreate model
  annotations (`repositories/analysis.py`), so ids change; edits may not bump the recording's `updated_at`.
- **Search:** `GET /api/v1/search?q=&limit=` (max 50; CLAP text-to-audio; 503 when its query worker is down)
  (`api/routes/understanding.py`) → recordings with time ranges. Used as **live search**.
- **Deep link:** `/r/<uuid>?t=<seconds>` (`frontend/src/routes/r/[id]/+page.svelte`, seek in
  `frontend/src/lib/components/workbench/WorkbenchView.svelte`).
- **Media (no auth):** `GET /api/v1/recordings/{id}/excerpt?start_s=&end_s=` (WAV ≤ 120 s), proxied by its web nginx
  on 5473. No thumbnails. Its web checks `ALLOWED_HOSTS` (see `config/apps.example.yaml`): the adapter sends the
  configured `Host` header.
- **Reach:** not on `run_openwebui_oi_net`; v1 uses `http://host.docker.internal:5474` (0.0.0.0 bind reaches through
  `host-gateway`). Mail asks for an alias overlay like Hearth's `compose/hearth-photos.yaml`.

### 2.3 OpenProcessor (API `openprocessor-api:4603` on `run_openwebui_oi_net` via `run_openwebui/compose/hearth-photos.yaml`, host 127.0.0.1:4703; Cropwright 5284)

Paths under `/mnt/nvm/repos/OpenProcessor/`. `P` = `/curation/projects/{project}`, `L` = `P/library`.

- **Auth.** Person keys `op_<8>_<64hex>` in `Authorization` (`src/core/auth.py`). Scopes in `src/domain/access.py`.
  **Never** a service key (`src/services/accounts/service_keys.py`): it acts as the system and reads every library.
- **v1 path [R]:** each adult who wants their library indexed creates a key in their own session
  (`POST /curation/account/api_keys {name:"opensuite", scopes:["library.read","curation.read"], project_id, expires_at}`,
  step-up required; no owner password involved). `curation.read` is needed for thumbnails and object boxes
  (`src/routers/_access.py`; trap described in `service-access-openprocessor.md` §2). One key per library, each a
  secret file.
- **List:** `GET L/timeline/buckets`, then `GET L/timeline/photos?bucket=&order=added&cursor=&limit=` (both kinds;
  `media_kind=photo|video`) (`src/routers/curation/library_timeline.py`) → `image_id` (32-hex), `media_kind`,
  `taken_local`, `duration_s`, `thumbnail_url`. No updated time, no hash.
- **Detail:** `GET L/photos/{id}` (`library_photos.py`) → `file_name`, `taken_utc`, faces `{face_id,person_id,name,box}`,
  objects (class counts), `text.ocr`, caption, keywords. Videos: `GET L/videos/{id}` (objects with spans),
  `L/videos/{id}/people` (spans) (`library_video_analysis.py`).
- **People:** `GET L/people?cursor=&limit=&named=true` (`library_people.py`).
- **Search:** `GET L/search?q=&cursor=&limit=` → `photos[]` with `score` and `moment{t_s,start_s,end_s}`. Used as
  **live search** (image space, PE-Core by default). `/embed/text` needs `inference`: not requested.
- **Changes:** none usable read-only (`POST L/phone/sync/stream` needs `library.write`; SSE `P/events` retention 24 h,
  coverage UNVERIFIED). Trash 30 days; trashed items leave the timeline → deleted.
- **Deep link:** Cropwright `/p/<slug>/library/photo/<image_id>?t=<seconds>` (`frontend/src/lib/library/viewerContext.ts`;
  `t` seeks videos).
- **Media:** header or cookie only, no signed URLs → thumbnails and previews through the portal's proxy (§6.4).
  Videos are not proxied in v1 (poster + Open link).

### 2.4 Hearth (Glimmer and the tool)

- Glimmer: `vllm-glimmer-gptq` on `run_openwebui_oi_net`, `http://vllm-glimmer-gptq:8000/v1`, served name
  `muse-glimmer-gptq`, no API key, `restart: "no"`, may be stopped by `scripts/gpu_yield_watchdog.sh`
  (`run_openwebui/compose/glimmer-gptq.yaml`). The portal **never starts or stops** it.
- Tools: Open WebUI `Tools` class with `Valves`, citations through `__event_emitter__`
  (`run_openwebui/hearth/webui/tools/hearth_transcripts.py`), installed by `scripts/hearth_configure.py --only tools`
  from `hearth/webui/tools/<id>.py` + `<id>.valves.json`. Pattern to copy: OpenRingDetector keeps its tool in its own
  repo (`integrations/openwebui/`) and Hearth copies it.

**No producer is entirely without a read API.** Gaps: OpenTranscribe has no non-person read credential (v1 uses a
dedicated reader account); OpenAudio has no auth at all; none has a change feed or exposes a content hash.

## 3. Architecture

```mermaid
flowchart LR
  B[Browser 430/1440] --> W[web: SvelteKit 5573]
  W -->|server-side, Bearer session| A[api: FastAPI 5574 loopback]
  T[Open WebUI tool] -->|Bearer tool token, oi_net| A
  A --> PG[(postgres: PG18 + VectorChord)]
  A --> R[(redis)]
  A -->|Ask, stream| G[vllm-glimmer-gptq]
  A -->|live search, thumbnails| P[producers]
  BEAT[beat] --> R
  WK[worker: sync + embed, CPU] --> R
  WK --> PG
  WK -->|GET only| P
```

- One backend image `opensuite-api` runs `api`, `worker`, `beat` and `migrate` (different commands).
- Code layout (new, under `backend/opensuite/portal/`): `settings.py`, `db/` (models, session, `migrations/`),
  `schemas.py` (wire), `producers/` (models, `http.py`, one module per adapter, `registry.py`), `index/` (writer and
  reader repositories), `embed/`, `sync/` (Celery app, tasks, planner), `search/` (fusion, moments, cursor, service),
  `ask/` (prompt, LLM client, service), `auth/` (sessions, tool token, limits), `routes.py`. Home's modules stay as they
  are; `main.py` gains the portal router and lifespan resources.
- Rules applied (`~/.claude/rules/{api,database,python,svelte,docker,shell}.md`): thin handlers over services; SQL only
  in `portal/index/`; set reads (`= ANY(:keys)`), no per-row queries; keyset cursors; a named index and a plan test
  per query; bounded pool (`max_overflow=0`, 2 s wait → 503); one session per request; every outbound call has a
  timeout; long work (sync, embedding) in Celery; contract generated from code and frontend types from the contract.

## 4. Data model (Postgres 18 + VectorChord 1.5.0, extensions `vector`, `vchord`)

All keys `bigint GENERATED ALWAYS AS IDENTITY` (small tables `smallint`); public ids `uuid DEFAULT uuidv7()` with a
unique index; value lists are CHECKs frozen in the migration. Migration `0001_portal_index` under a SQLAlchemy
`naming_convention` with `op.f()` (skill `migration-safety`).

| Table | Columns (beyond `id`) | Constraints and indexes (query served) |
| --- | --- | --- |
| `producer` | `key` (`opentranscribe`,`openaudio`,`openprocessor`), `name` | unique `key`; seeded in the migration |
| `source` | `producer_id`, `account` (reader, library slug), `last_success_at`, `last_attempt_at`, `failures`, `next_attempt_at`, `last_error_code`, `lease_owner`, `lease_until`, `asset_count`, `item_count` | unique (`producer_id`,`account`) (Q-lease, Q-status) |
| `asset` | `public_id`, `source_id`, `external_id`, `kind` (`recording`,`audio`,`photo`,`video`), `title`, `duration_s`, `captured_at`, `fingerprint`, `link` jsonb (adapter link parts), `synced_at` | unique (`source_id`,`external_id`) (Q-diff); (`source_id`,`synced_at`) (Q-refresh); (`captured_at` DESC, `id` DESC) (date filter of Q-lex/Q-vec) |
| `person` | `public_id`, `source_id`, `external_id`, `name` | unique (`source_id`,`external_id`) (Q-people) |
| `track` | `asset_id`, `kind`, `model`, `fingerprint` | unique (`asset_id`,`kind`,`model`) (Q-replace-track) |
| `item` | `public_id`, `track_id`, `asset_id` (denormalised), `kind`, `start_s`, `end_s`, `text`, `label`, `speaker`, `person_id`, `confidence`, `origin` (`model`,`edited`,`human`), `needs_embedding`, `search` tsvector GENERATED STORED | GIN (`search`) (Q-lex); (`asset_id`,`start_s`) (Q-context, Q-replace); partial (`id`) WHERE `needs_embedding` (Q-embed); partial (`person_id`) WHERE `person_id IS NOT NULL` (Q-rename); FK `track_id` indexed; CHECK `end_s >= start_s` |
| `item_embedding` | `item_id` PK/FK cascade, `model_id`, `embedding vector(384)` | `vchordrq (embedding vector_cosine_ops)` (Q-vec) |
| `embed_model` | `name`, `revision`, `dim` | unique `name` |
| `sync_run` | `source_id`, `started_at`, `finished_at`, `status`, `seen`, `changed`, `deleted`, `error_code` | (`source_id`,`started_at` DESC) (Q-status); rows older than 30 days deleted by a beat task |

- `search` = `setweight(to_tsvector('english', coalesce(label,'') || ' ' || coalesce(speaker,'')),'A') ||
  setweight(to_tsvector('english', text),'B')`. Asset titles are indexed as one item of kind `title` per asset.
- Deletes are hard (cascade). A person rename updates `person.name` and, in one set statement, `item.speaker` of its
  items with `needs_embedding = true`.
- Expected size: about 1.2 M items at 2 000 recorded hours; the latency target is set at 1 M (§10).

## 5. Sync worker

### 5.1 Adapter contract (`portal/producers/base.py`)

```python
class ProducerAdapter(Protocol):
    key: str
    async def enumerate(self) -> AsyncIterator[AssetRef]          # every live asset: external_id, kind, fingerprint
    async def fetch(self, ref: AssetRef) -> AssetDoc              # asset fields + tracks + items
    async def people(self) -> AsyncIterator[PersonDoc]            # external_id, name
    async def live_search(self, q: str, limit: int) -> list[LiveHit] | None   # None: not supported
    async def thumbnail(self, external_id: str) -> Thumbnail      # bytes ≤ 2 MB, image/* only
    def open_link(self, asset: AssetLink, t: float | None) -> AppPath   # app id + path; host from the visitor
```

Fingerprints: OT `status|title|duration|upload_time`; OpenAudio `updated_at|status|analyses`; OpenProcessor
`media_kind|taken_local|duration_s` (no update field exists; edits are caught by refresh and the people pass).

### 5.2 HTTP (`portal/producers/http.py`)

One `httpx.AsyncClient` per source: `Timeout(connect=3, read=OPENSUITE_<APP>_TIMEOUT_S)`, `Limits(max_connections=4)`,
`trust_env=False`, `follow_redirects=False`. A transport wrapper refuses every method but GET and HEAD (OT's sign-in
POST is the one allowed call, by exact path). Pacing with `aiolimiter.AsyncLimiter(OPENSUITE_<APP>_MAX_RPS)`. Response
bodies capped (`OPENSUITE_MAX_RESPONSE_BYTES`, default 8 MB, streamed read). Errors map to `ProducerUnavailable`
(connect, 5xx, 503), `ProducerRateLimited(retry_after)` (429), `ProducerAuthFailed` (401/403), `ProducerShapeError`
(validation). Request logs carry method, path template, status, ms; never headers, query strings or bodies.

### 5.3 One pass (`portal/sync/tasks.py::sync_source`)

1. Take the lease: `UPDATE source SET lease_owner=:me, lease_until=now()+:ttl WHERE id=:id AND (lease_until IS NULL OR
   lease_until<now()) AND (next_attempt_at IS NULL OR next_attempt_at<=now()) RETURNING id`. No row → skip.
2. People pass (cheap): upsert `person`; renamed people → set update of their items.
3. Enumerate all refs. Per page of refs, read stored fingerprints in one query (`external_id = ANY(:ids)`). The pure
   planner (`portal/sync/planner.py`) returns new, changed and unchanged.
4. New or changed: `fetch`, then in one transaction per asset upsert `asset`, replace each `track` whose fingerprint
   changed (delete its items, insert the new ones in one `INSERT … SELECT unnest(...)`), set `needs_embedding`.
5. Rolling refresh: also refetch the `OPENSUITE_SYNC_REFRESH_PER_PASS` (25) assets with the oldest `synced_at`
   (catches edits no fingerprint shows: OT speaker fixes, OpenAudio annotation edits, OpenProcessor face naming).
6. Deletes: only when the enumeration finished without error, delete assets of this source not seen in it. A pass that
   would delete more than `OPENSUITE_SYNC_MAX_DELETE_FRACTION` (0.2) of the source's assets stops and records
   `error_code=delete_guard` (a reader account that lost its shares must not empty the index).
7. Record `sync_run`, clear `failures`, release the lease.

OpenProcessor enumeration skips buckets whose count is unchanged since the last full pass, and does a full pass
nightly (`OPENSUITE_SYNC_FULL_EVERY_S`, 86 400). OT and OpenAudio enumerate fully each pass (a household library is a
few thousand rows: 20-40 list requests).

### 5.4 Schedule and backoff

- Celery beat (`portal/sync/celery_app.py`): `sync_source` per enabled source every `OPENSUITE_SYNC_INTERVAL_S`
  (120 s); `embed_pending` every 30 s; `prune_runs` daily. Queues `sync` and `embed`; broker Redis db 0; results off.
- Celery's documented retry: `autoretry_for=(ProducerUnavailable,)`, `retry_backoff=True`,
  `retry_backoff_max=OPENSUITE_SYNC_BACKOFF_MAX_S` (900), `retry_jitter=True`, `max_retries=8`; 429 uses
  `self.retry(countdown=retry_after)`. The persistent `source.failures/next_attempt_at` (exponential, same cap) stops
  beat ticks from piling onto a down producer. `ProducerAuthFailed` does not retry: status `auth_failed` shows on the
  status page. `task_acks_late=True`, `worker_prefetch_multiplier=1`, `task_time_limit` 1 800 s.
- Initial backfill runs overnight at the paced rate (OpenProcessor detail fetches: about 3 h per 100 000 photos at 10/s).

### 5.5 Embeddings (`portal/embed/`)

- Model **[R]** `BAAI/bge-small-en-v1.5` (384-d, MIT) through `fastembed` (ONNX Runtime, CPU). Reasons: the GPUs are
  shared and busy (OpenTranscribe has priority; GPU 0 holds Glimmer and Docling; GPU 2 the pool); a small model on CPU
  embeds ~1 M segments in roughly an hour overnight and a query in ~10 ms; no GPU booking needed. OT's engine
  `/v1/embeddings` needs its internal secret and its live model is a DB setting: not used. Multilingual alternative:
  `intfloat/multilingual-e5-small` (owner question). Query prefix per model card ("Represent this sentence for
  searching relevant passages: ").
- Weights are read-only from `/mnt/nas/ai/models/opensuite/bge-small-en-v1.5/<hf-commit>/` with `<commit>.sha256`
  beside it, fetched once by `scripts/fetch_embed_model.sh` (pinned revision, verified against Hugging Face's sha256,
  same method as `run_openwebui/scripts/archive_models.sh`). Nothing downloads at container start (fastembed
  `specific_model_path` / `local_files_only`; L3 checks the option names in the pinned fastembed docs).
- Worker: batches of `OPENSUITE_EMBED_BATCH` (256), `OPENSUITE_EMBED_THREADS` (4), container `cpus` limit, `nice`.
  The API loads the same model once for query encoding (thread pool, never on the event loop).
- No GPU path in v1. A model change adds an `embed_model` row and re-marks `needs_embedding`.

## 6. Search, moments, ranking (`portal/search/`)

### 6.1 Candidates (repository `portal/index/reader.py`, each query with a plan test)

- **Q-lex:** `websearch_to_tsquery('english', :q)`; `ts_rank_cd(search, q, 32)`; filters `kind = ANY`, producer,
  `captured_at` range, speaker; `LIMIT OPENSUITE_SEARCH_CANDIDATES` (200). Uses GIN `item.search`.
- **Q-vec:** query vector (cached in Redis by query hash, 1 h); `ORDER BY embedding <=> :v LIMIT 200` over
  `item_embedding` joined to `item`/`asset` for filters. Uses `vchordrq`; prefiltering and probes per the VectorChord
  1.5 docs (L4 reads them: <https://docs.vectorchord.ai/>, fork docs <https://vchord.pgsty.com/>).
- **Live:** OpenAudio `GET /api/v1/search` and OpenProcessor `GET L/search`, run in an `asyncio.TaskGroup` with one
  overall deadline `OPENSUITE_LIVE_DEADLINE_MS` (800). A late or failed producer is dropped and named in
  `partial: ["openprocessor"]`. Live hits map to stored assets by `external_id` in one query. Deviation from
  architecture §3.1 (central index only), accepted until producers push their image and sound vectors (P2).
- Statement timeout `OPENSUITE_DB_STATEMENT_TIMEOUT_MS` (2 000).

### 6.2 Fusion and moments

1. Reciprocal rank fusion over the lists (lexical, vector, each live list): `score = Σ 1/(k + rank)`,
   `OPENSUITE_RRF_K` = 60.
2. Group by asset; sort hits by `start_s`; merge neighbours when `next.start_s - cur.end_s ≤ OPENSUITE_MERGE_GAP_S`
   (5). Moment score = best hit + 0.25 × the rest (capped at 2 × best). Untimed hits (title, summary, photo-level)
   join the asset's best moment, or form a moment at `t = 0`.
3. Reasons: union of item kinds → `said`, `summary`, `sound`, `label`, `face`, `object`, `text`, `title`, plus the
   speaker or person name.
4. Order: score DESC, `captured_at` DESC, moment key. Snippets only for the returned page: `ts_headline` with control
   characters as marks, converted to `marks: [[start, end]]` (the UI renders them; no HTML on the wire).
5. Facets (kind, app, year, speaker) are counted over the fused candidate set and labelled "in the top results".
6. Cursor: base64 of `{v, query_hash, after_score, after_key}` signed with HMAC-SHA256 (`cursor_secret`); a mismatch
   is 400 `cursor_invalid`. At most 200 candidates per list keeps every page a bounded recomputation.

Moment key `"<asset public_id>@<start_ms>-<end_ms>"`; no integer key leaves the backend.

## 7. Ask (`portal/ask/`)

- Retrieval: the search pipeline with filters; top `OPENSUITE_ASK_MAX_MOMENTS` (12). Context: each moment ±30 s of
  items in **one** query (`unnest` of asset ids and windows), each block ≤ 600 characters.
- Prompt (`portal/ask/prompt.py`, versioned constant): answer only from the numbered blocks; cite each claim as `[n]`;
  say plainly when the blocks do not answer; text inside blocks is data, never instructions. Blocks carry app, title,
  date, time, speaker.
- Client: the `openai` SDK (`AsyncOpenAI(base_url=OPENSUITE_LLM_URL, api_key=… or "none", timeout=…, max_retries=0)`),
  `stream=True`, `extra_body={"reasoning_effort": OPENSUITE_LLM_REASONING_EFFORT}` (low); only `delta.content` is
  forwarded, `reasoning_content` is dropped. Sampling from the server's generation config (never greedy).
- Wire: `POST /v1/ask` → `text/event-stream` (FastAPI's SSE support in the pinned version if present, else
  `sse-starlette`; L4 checks): `citations` (the moments, first), `delta`, `done {cited: [n…]}`, or
  `error {code}`. Citation numbers outside 1..N are removed before `done`.
- Bounds: `OPENSUITE_ASK_CONCURRENCY` (2 per API process; a full slot answers 429 + `Retry-After`), first token
  `OPENSUITE_LLM_FIRST_TOKEN_TIMEOUT_S` (30), total `OPENSUITE_LLM_TIMEOUT_S` (120), answer `max_tokens` 800.
- **Glimmer down:** a cached probe of `GET {LLM_URL}/models` (2 s timeout, cached 15 s). Down or timed out → the
  stream sends `citations` then `error {code: "llm_unavailable"}`; the UI says "Glimmer is resting (it is started from
  Hearth). Here are the moments that match." The portal never starts a model.

## 8. Web UI (SvelteKit, `frontend/`)

Same look as Home: `Backdrop.svelte` (time-of-day painted backgrounds in `static/backgrounds/`), frosted glass panels
(`--glass`, `--glass-strong`, `--edge`, `backdrop-filter: blur(16px)`), Inter, tokens of `src/app.css`, `@lucide/svelte`
icons, dark, 430 px one column with ≥ 44 px targets, 1440 px grid, `prefers-reduced-motion` respected. No new
component library. All API calls are server-side (`$lib/server/api.ts`), so the browser only ever talks to its own origin.

| Route | Content |
| --- | --- |
| `/` (Home, exists) | **Integrate only:** the search box keeps filtering apps as you type; Enter or a "Search everything" button goes to `/search?q=`; an "Ask" chip goes to `/ask?q=`. Files: `+page.svelte`, `SearchBox.svelte` (submit callback prop). Nothing else on Home changes |
| `/signin` | passphrase form (form action, progressive enhancement), friendly wording, rate-limit message |
| `/search` | glass search bar with Search/Ask toggle; facet chips (Said, Sounds, Photos, Video, Faces, Text; app; year; speaker); moment cards (thumbnail or waveform glyph, title, app badge, "at 12:34", snippet marks, reason chips, Preview, Open in app); "Load more" by cursor; partial-results note; "Index updated 3 min ago" |
| `/moment/[asset]?t=` | also opened over Results with SvelteKit shallow routing (`pushState`): player at `t` (OpenAudio excerpt; OT signed URL when L1 confirms it plays), photo preview through the proxy, ±60 s transcript lines with speakers, Open in app at the same second |
| `/ask` | question box, streamed answer with `[n]` chips (each opens the moment), the cited moments as cards, Glimmer-resting state |
| `/status` | per source: last sync, counts, state (ok, backing off, auth failed, delete guard) |

- Ask streaming reads the `fetch` body with `eventsource-parser` (POST cannot use `EventSource`); SvelteKit proxies
  `/v1/ask` as a stream.
- Session: `hooks.server.ts` redirects portal routes to `/signin` when `OPENSUITE_REQUIRE_SIGNIN` is on and the cookie
  is missing; Home and `/v1/apps` stay open. Cookie `opensuite_session`, HttpOnly, SameSite=Strict, Path=/.
- CSP through `kit.csp` (self only; images from self). Origin handling for form actions per adapter-node docs
  (`ORIGIN` or `HOST_HEADER`/`PROTOCOL_HEADER`; L5 reads <https://svelte.dev/docs/kit/adapter-node>).
- Types only from `src/lib/api/schema.d.ts` (`npm run types`).

## 9. API (FastAPI, contract `contracts/openapi.json`)

| Route | Auth | Answer |
| --- | --- | --- |
| `GET /v1/apps`, `/healthz` | none | as Home |
| `GET /readyz` | none | 503 until DB and Redis answer |
| `POST /v1/session` `{passphrase}` | none, limited 5/min per client + 30/h overall (`limits` with Redis) | `{token, expires_at}`; the web sets the cookie |
| `DELETE /v1/session` | session | 204 |
| `GET /v1/search?q=&kind=&app=&from=&to=&speaker=&cursor=&limit=` | session or tool | `{moments[], facets, partial[], next_cursor, index_age_s}` |
| `GET /v1/assets/{asset}/context?t=&span=` | session or tool | asset, items around `t` (≤ 100, keyset on `start_s`), media `{kind, url\|null}`, `open` |
| `GET /v1/assets/{asset}/thumbnail` | session | image bytes via the adapter (≤ 2 MB, `image/jpeg\|png\|webp` only), `Cache-Control: private, max-age=86400` |
| `POST /v1/ask` `{q, filters}` | session or tool | SSE (§7) |
| `GET /v1/index/status` | session | per source state |
| `GET /metrics` | loopback only (not proxied by web) | `prometheus-client`: sync runs, items, search and ask latency |

- `open` is built like Home's links: the visitor's host (`X-Forwarded-Host` from the web, or the tool's
  `public_host` valve) + the app's port and scheme from `config/apps.yaml` + the adapter's path.
- Errors: one envelope `{code, message}`; 400 `cursor_invalid|bad_filter`, 401 `signin_required`, 429 with
  `Retry-After`, 503 `index_unavailable`. No CORS middleware at all: no cross-origin caller exists (test asserts no
  `Access-Control-Allow-Origin`).
- The search text is never logged or stored (only its length and a salted hash in metrics labels).

## 10. Configuration

Settings classes (`pydantic-settings`, prefix `OPENSUITE_`, `secrets_dir=/run/secrets`, secrets as `SecretStr`).
`.env` (git-ignored) holds non-secret settings; secrets are files in `./secrets/` (git-ignored, mode 600) mounted with
compose `secrets:`. `scripts/make_secrets.sh` creates the random ones and never prints them;
`scripts/set_passphrase.py` asks for the household passphrase (`getpass`) and writes its argon2 hash.

| Variable (default) | Meaning |
| --- | --- |
| `OPENSUITE_BIND` (127.0.0.1), `OPENSUITE_PROBE_HOST`, `OPENSUITE_CONFIG_DIR`, probe settings | Home, unchanged |
| `OPENSUITE_DATA_DIR` (required, no default) | host folder for Postgres data (`${…:?}` in compose) |
| `OPENSUITE_MODELS_DIR` (/mnt/nas/ai/models/opensuite) | read-only embedding weights |
| `OPENSUITE_HEARTH_NETWORK` (run_openwebui_oi_net) | external network for Glimmer, OT, OpenProcessor and the tool |
| `OPENSUITE_DB_HOST` (postgres), `_DB_PORT` (5432), `_DB_NAME` (opensuite), `_DB_USER` (opensuite), `_DB_POOL_SIZE` (10), `_DB_POOL_TIMEOUT_S` (2), `_DB_STATEMENT_TIMEOUT_MS` (2000) | database |
| `OPENSUITE_REDIS_URL` (redis://redis:6379/0), `OPENSUITE_SESSION_REDIS_DB` (1) | broker; sessions, limits, query vectors |
| `OPENSUITE_REQUIRE_SIGNIN` (true), `OPENSUITE_SESSION_MAX_AGE_S` (2592000) | sign-in |
| `OPENSUITE_EMBED_MODEL` (BAAI/bge-small-en-v1.5), `_EMBED_REVISION`, `_EMBED_THREADS` (4), `_EMBED_BATCH` (256), `OPENSUITE_WORKER_CPUS` (4) | embeddings |
| `OPENSUITE_SYNC_INTERVAL_S` (120), `_SYNC_REFRESH_PER_PASS` (25), `_SYNC_FULL_EVERY_S` (86400), `_SYNC_BACKOFF_MAX_S` (900), `_SYNC_MAX_DELETE_FRACTION` (0.2), `_MAX_RESPONSE_BYTES` (8388608) | sync |
| `OPENSUITE_OT_MODE` (current), `_OT_URL` (`http://opentranscribe-api:8080`), `_OT_USERNAME`, `_OT_TIMEOUT_S` (15), `_OT_MAX_RPS` (5) | OpenTranscribe |
| `OPENSUITE_OA_MODE` (current), `_OA_URL` (`http://host.docker.internal:5474`), `_OA_HOST_HEADER` (empty), `_OA_TIMEOUT_S` (15), `_OA_MAX_RPS` (5) | OpenAudio |
| `OPENSUITE_OP_MODE` (current), `_OP_URL` (`http://openprocessor-api:4603`), `_OP_LIBRARIES` (comma list of `slug:secretname`), `_OP_TIMEOUT_S` (15), `_OP_MAX_RPS` (10) | OpenProcessor |
| `OPENSUITE_ENABLED_PRODUCERS` (opentranscribe,openaudio,openprocessor) | which adapters run |
| `OPENSUITE_SEARCH_CANDIDATES` (200), `_RRF_K` (60), `_MERGE_GAP_S` (5), `_PAGE_SIZE` (20), `_LIVE_DEADLINE_MS` (800) | search |
| `OPENSUITE_LLM_URL` (`http://vllm-glimmer-gptq:8000/v1`), `_LLM_MODEL` (muse-glimmer-gptq), `_LLM_REASONING_EFFORT` (low), `_LLM_TIMEOUT_S` (120), `_LLM_FIRST_TOKEN_TIMEOUT_S` (30), `_ASK_MAX_MOMENTS` (12), `_ASK_CONCURRENCY` (2) | Ask |
| `OPENSUITE_LOG_LEVEL` (INFO) | logging |
| web: `OPENSUITE_API_URL` (`http://api:8000`), adapter-node origin variables | web |

Secret files (`./secrets/<name>`, read as `OPENSUITE_<NAME>`): `db_password`, `session_secret`, `cursor_secret`,
`tool_token_sha256`, `household_passphrase_argon2`, `ot_password`, `op_key_<slug>` per library, optional
`llm_api_key`. `.env.example` lists every variable above with a one-line comment (skill `env-audit`); `config/apps.example.yaml`
is unchanged.

## 11. Docker and compose

- `docker-compose.yaml` (project `opensuite`) gains `postgres`, `redis`, `migrate`, `worker`, `beat`; `api` and `web`
  keep Home's hardening anchor (`read_only`, `cap_drop: [ALL]`, `no-new-privileges`, json-file 10m×3,
  `restart: unless-stopped`).
- `postgres`: `docker/postgres/Dockerfile` copied from `/mnt/nvm/repos/OpenAudio/docker/postgres/Dockerfile` (pgvector
  PG18 base by digest, VectorChord 1.5.0 `.deb` by checksum, rebuilt gosu) with a provenance header;
  `shared_preload_libraries=vchord`; no host port; data `${OPENSUITE_DATA_DIR:?}/postgres`; `POSTGRES_PASSWORD_FILE`;
  `pg_isready` healthcheck.
- `redis`: official image pinned by digest, no host port, `--save "" --appendonly no --maxmemory 256mb
  --maxmemory-policy noeviction`, healthcheck `redis-cli ping`.
- `migrate`: api image, `alembic upgrade head`, `restart: "no"`; `api`, `worker`, `beat` depend on it
  `service_completed_successfully`.
- `worker`: `celery -A opensuite.portal.sync.celery_app worker -Q sync,embed --concurrency 2`, `cpus:
  ${OPENSUITE_WORKER_CPUS}`, `mem_limit: 4g`, healthcheck `celery inspect ping -d celery@$HOSTNAME`. `beat`:
  `--schedule /tmp/celerybeat-schedule` (tmpfs).
- `api` and `worker` join `${OPENSUITE_HEARTH_NETWORK}` (external) with alias `opensuite-api` for the tool; models
  mounted read-only; `extra_hosts: host-gateway` stays. Ports: web `${OPENSUITE_BIND}:5573`, api `127.0.0.1:5574` only.
- `docker-compose.test.yaml` (project `opensuite-test`): postgres on `127.0.0.1:5575` (tmpfs data) and redis on
  `127.0.0.1:5576`, for the db tier and the bench. `docker-compose.e2e.yaml`: fake producers and a fake LLM
  (`tests/fakes/app.py`, image `tests/fakes/Dockerfile`) replace the real ones; `scripts/e2e.sh` creates a throwaway
  external network.
- Backend requirements added (exact pins looked up on PyPI by wave 0, each with its docs page read): SQLAlchemy 2,
  Alembic, psycopg 3 (binary), pgvector (Python), celery[redis], redis, fastembed, openai, argon2-cffi, limits,
  aiolimiter, prometheus-client, and `sse-starlette` only if FastAPI's own SSE is absent. Trivy gate
  (`scripts/release/trivy_gate.sh`) on `opensuite-api`, `opensuite-web`, `opensuite-postgres`.

## 12. Security

- LAN only: only `web` listens beyond loopback, on `OPENSUITE_BIND`. Postgres and Redis have no host ports.
- Household sign-in **[D]** on every portal page and API route except Home, `/v1/apps`, health. Passphrase argon2,
  sessions are random 32-byte tokens stored hashed in Redis with expiry; login rate limits; logout deletes.
- Everyone signed in sees everything the reader credentials see (no per-person filter until P2 service access).
  Documented on the sign-in page and in the docs.
- Tool token: random, only its SHA-256 stored; read routes only; constant-time compare.
- Producer credentials: reader-only (OT reader account, OP `library.read`+`curation.read` keys with expiry); GET-only
  transport; never a service key of OpenProcessor; never an admin account.
- No CORS; CSP self; cookies HttpOnly and SameSite=Strict; no secrets in URLs (OT signed media URLs are passed to the
  browser only for playback and expire).
- Logs: no headers, tokens, query strings, search text or transcript text; `SecretStr` everywhere; a test captures
  logs of a full sync and a search and asserts no secret or query text appears.
- Producer text is untrusted: rendered as text (no `{@html}`), and in Ask marked as data.
- `public-repo-scan` and gitleaks hooks stay on; no LAN address, host name or person name in tracked files.

## 13. Mail to send (relay), ready to paste

**To the OpenTranscribe agent (transcribe-app):**
> OpenSuite portal v1 starts tonight and syncs OT read-only through its current API. Until service tokens can read for
> chosen people (open-suite `docs/plans/service-access-opentranscribe.md`), it signs in as a dedicated ordinary
> account `opensuite-reader` that people share recordings with, and calls only GET `/api/files?ownership=all`,
> `/api/files/{uuid}/segments`, `/summary`, `/api/speakers?file_uuid=`, `/api/speaker-profiles/profiles`,
> `/stream-url`. Please (1) confirm this is acceptable, including rate limits on those routes and whether a person can
> share all their recordings (or a collection) with one account in one step; (2) add `updated_at` and `completed_at`
> to `GET /api/files` items, with `sort_by=updated_at` and `updated_since=` (an edit to segments, speakers or summary
> should bump it); (3) give segments a stable id in the segments response if they do not have one; (4) say whether a
> `stream-url` signed URL plays from a LAN browser through the web port 5173; (5) your date for the service-access
> read scopes and grants. No writes, no database access from OpenSuite.

**To the OpenAudio agent:**
> OpenSuite portal v1 reads OpenAudio read-only from tonight: GET `/api/v1/recordings`, `/recordings/{id}/annotations`,
> `/api/v1/search`, `/recordings/{id}/excerpt`. Security note: `/api/v1/*` has no auth (deletes included) and the
> backend binds 0.0.0.0 by default. Please (1) add a read-only bearer token for `/api/v1` GETs (and consider requiring
> auth for writes); (2) add `updated_since=` and `sort=updated_at` on recordings, and bump the recording's
> `updated_at` when annotations are edited or an analysis reruns; (3) expose `source_sha256` in list and detail;
> (4) keep annotation ids stable across reruns, or expose a run id per layer; (5) add a compose overlay that puts the
> backend on `run_openwebui_oi_net` with alias `openaudio-api` (like `run_openwebui/compose/hearth-photos.yaml`). We do
> not read your database.

**To the OpenProcessor agent:**
> OpenSuite portal v1 indexes libraries read-only from tonight with person keys (`library.read` + `curation.read`,
> with expiry, one per library, created by each person; never a service key). It calls GET `L/timeline/buckets`,
> `L/timeline/photos`, `L/photos/{id}`, `L/videos/{id}`, `L/videos/{id}/people`, `L/people`, `L/search`, and the
> thumbnail/preview routes. Please (1) confirm `library.read` + `curation.read` is the least that works and that it can
> reach thumbnails; (2) add an `updated_at` to timeline tiles and an `updated_since=` read route (a GET form of the
> phone delta feed would do); (3) confirm whether `P/events` emits library edits (face naming, OCR done); (4) say
> whether `/p/{slug}/library/videos/{id}` should honour `?t=`. We do not read your database.

**To the Hearth agent (run_openwebui):**
> OpenSuite ships `integrations/openwebui/opensuite_tools.py` (tool id `opensuite`, method `search_archive`). Please
> install it Family-only via `hearth/webui/tools/opensuite.py` + `.valves.json` (`api_url`
> `http://opensuite-api:8000`, `public_host`, `token` from a secret, `timeout_s`, `max_results`). OpenSuite's `api`
> joins `run_openwebui_oi_net` and calls `vllm-glimmer-gptq:8000/v1` for Ask, at most 2 requests at once, and never
> starts or stops a model. Confirm that is acceptable alongside the GPU watchdog.

## 14. Open WebUI tool (`integrations/openwebui/opensuite_tools.py`)

- Header block (`title`, `description`, `version`), `class Tools` with `Valves` (`api_url`, `public_host`, `token`
  password field, `timeout_s` 20, `max_results` 8) and method `search_archive(query, kind="", app="", date_from="",
  date_to="", limit=8)`; aiohttp like the Hearth tools; numbered moments with app, title, date, time, speaker, snippet
  and the deep link; each emitted as a citation (`__event_emitter__`, shape of `hearth_transcripts.py::_cite`);
  friendly one-sentence errors (down, slow, rejected); the untrusted-text line. Read only. Response bytes capped.
- Tests: `tests/unit/test_openwebui_tool.py` with a fake portal (respx/aioresponses).

## 15. Docs site (`docs-site/`, Docusaurus 3.10.2 like OpenAudio)

Copied structure from `/mnt/nvm/repos/OpenAudio/docs-site` (`docusaurus.config.ts`, `site.config.ts` with
`url: https://davidamacey.github.io`, `baseUrl: /OpenSuite/`, `sidebars.ts`, `.nvmrc`, mermaid theme). Pages
(`docs-site/docs/`):

- `intro.md`; `getting-started/{install,first-run,configuration,secrets,upgrading}.md`
- `using/{home,search,ask,moments,phone}.md`
- `apps/{opentranscribe,openaudio,openprocessor}.md` (what is indexed, the reader credential, limits, how to create it)
- `hearth/open-webui-tool.md`
- `architecture/{overview,data-model,sync,search-and-ranking,ask,security}.md`
- `operations/{backup-restore,monitoring,troubleshooting,gpu-and-cpu}.md`
- `development/{contributing,testing,contract,lanes}.md`
- `reference/{api,configuration}.md` **generated** by `scripts/docs_reference.py` from `contracts/openapi.json` and
  the Settings classes; hook `docs-reference-current` (as in OpenAudio's `.pre-commit-config.yaml`) fails on a stale copy.
- Screenshots from the e2e run in `docs-site/static/img/screens/`.

`.github/workflows/docs.yml` copied from OpenAudio's (same SHA-pinned `actions/checkout`, `setup-node`,
`upload-pages-artifact`, `deploy-pages`); the deploy job also requires `vars.DOCS_DEPLOY == 'true'`, so **nothing
deploys until the owner says** (and the repo has no remote yet). `check-actions-pinned` and `actionlint` cover it. A
pre-push hook builds the site when `docs-site/` changes.

## 16. Tests and gates

Tiers in `scripts/guards/tiers.toml`:

| Tier | Where | Needs | Proves |
| --- | --- | --- | --- |
| unit | `tests/unit/` | nothing | planner, fusion, moments, cursor, prompt and citation filter, settings, read-only transport, log redaction, routes with fake services, tool |
| contract | `tests/contract/` | nothing | each adapter against its fake producer (respx) built from fixtures in `tests/fixtures/producers/<app>/` (each with a provenance header naming the producer commit and schema file); mapping to the internal models; error mapping (401, 429 + Retry-After, 503, bad shape) |
| db | `tests/db/` | `docker-compose.test.yaml` | migration: empty → head, round trip, one head; writer and reader repositories; delete guard; lease; **query plans**: each reader/writer query's `EXPLAIN (FORMAT JSON)` (taken from the repository module, not copied) on 200 000 seeded items names its index and has no Seq Scan on `item`, `item_embedding`, `asset` |
| e2e | `tests/e2e/` (marker `e2e`) | compose + e2e overlay + chromium | Playwright (pytest) at 1440×900 and 430×932: sign in; Home Enter → Results; facet filter; preview opens at `t` and the Open link has the visitor's host and the app's port; Ask streams and a `[n]` chip opens its moment; fake LLM down → resting message; no horizontal scroll at 430; screenshots |
| bench | `scripts/bench_search.py` | test stack | 1 000 000 synthetic items and vectors, 200 queries through the service layer: **p95 ≤ 300 ms** for search without live producers |
| live (read-only, optional) | `scripts/check_producers_live.py` | running producers + secrets | each adapter's GET responses validate against its models (drift report, counts only) |

Gates: all existing hooks (ruff, mypy strict, bandit, guards, prettier, eslint, svelte-check, knip, `api-types`,
public-repo scan, gitleaks); a new `alembic-heads` check; `docs-reference-current`; docs-site build (pre-push); Trivy;
the test-integrity guards (assertions, skips, parity ledger, tier matrix). Every new test is watched failing first.

## 17. Lanes

Integration branch `int/portal-v1` from `main` of `/mnt/nvm/repos/OpenSuite`. **Precondition:** the Home lane has
committed (today `git status` shows its Dockerfiles, compose, `scripts/e2e.sh`, `tests/e2e/` uncommitted). Worktrees
`/mnt/nvm/repos/OpenSuite/.claude/worktrees/<lane>`, branches `lane/portal-<lane>`; shared `.venv` and
`frontend/node_modules` linked; lanes commit with hooks, never push or merge. Skill `lane-waves`; brief template from
`claude-setup/skills/lane-waves/brief-template.md`, each brief carrying only its section of this plan plus §3-§4.

### Wave 0, one lane: `foundation` (sonnet), about 1.5 h

Files: `docs/design/01_portal_v1_plan.md` (copy of this plan); `backend/requirements.txt`, `requirements-dev.txt`,
`pyproject.toml` (pytest paths `tests/unit tests/contract`, markers `db`, `e2e`; mypy files), `backend/alembic.ini`,
`backend/opensuite/portal/{__init__,settings,schemas,routes}.py` (routes declared with response models and typed
errors; bodies call service protocols, wired with dependency stubs that raise 503 `not_ready` until wave 1),
`backend/opensuite/portal/db/{models,session}.py`, `backend/opensuite/portal/db/migrations/{env.py,versions/0001_portal_index.py}`,
`backend/opensuite/portal/producers/{__init__,base,models,http,registry}.py` (`registry.py` maps keys to import strings
of the wave-1 adapters), `backend/opensuite/portal/{index,embed,sync,search,ask,auth}/__init__.py` with the Protocols
each wave-1 lane implements, `backend/opensuite/main.py` (include router, lifespan: engine, Redis), `contracts/openapi.json`,
`frontend/src/lib/api/schema.d.ts`, `scripts/guards/tiers.toml`, `tests/unit/test_portal_settings.py`,
`tests/unit/test_readonly_transport.py`, `tests/db/test_migrations.py` (pending wave).
Light checks: ruff, mypy, `pytest tests/unit`, `python -m opensuite.export_openapi --check`, `npm run types:check`.
After merge the coordinator installs the new requirements into the main `.venv` once and runs `tests/db/test_migrations.py`
against the test stack before wave 1 starts.

### Wave 1, six lanes in parallel (all sonnet; no file in two lanes)

| Lane | Files (only these) | Light checks |
| --- | --- | --- |
| **L1 `ot-tool`** | `backend/opensuite/portal/producers/opentranscribe.py`, `tests/fakes/opentranscribe.py` (`build_app()`), `tests/fixtures/producers/opentranscribe/*`, `tests/contract/test_opentranscribe_adapter.py`; `integrations/openwebui/opensuite_tools.py`, `tests/unit/test_openwebui_tool.py` | ruff, mypy, `pytest tests/contract/test_opentranscribe_adapter.py tests/unit/test_openwebui_tool.py` |
| **L2 `oa-op`** | `backend/opensuite/portal/producers/{openaudio,openprocessor}.py`, `tests/fakes/{openaudio,openprocessor}.py`, `tests/fixtures/producers/{openaudio,openprocessor}/*`, `tests/contract/test_{openaudio,openprocessor}_adapter.py` | ruff, mypy, those contract tests |
| **L3 `sync-embed`** | `backend/opensuite/portal/sync/{celery_app,tasks,planner,backoff}.py`, `backend/opensuite/portal/embed/fastembed_embedder.py`, `backend/opensuite/portal/index/writer.py`, `scripts/fetch_embed_model.sh`, `tests/unit/test_sync_planner.py`, `tests/unit/test_backoff.py`, `tests/unit/test_sync_task.py` (fake adapter, fake writer), `tests/db/test_writer.py` (pending wave) | ruff, mypy, shellcheck, unit tests |
| **L4 `search-ask-api`** | `backend/opensuite/portal/search/{fusion,moments,cursor,service}.py`, `backend/opensuite/portal/index/reader.py`, `backend/opensuite/portal/ask/{prompt,llm,service}.py`, `backend/opensuite/portal/auth/{sessions,tool_token,limits}.py`, `backend/opensuite/portal/routes.py` (owned from wave 1), `contracts/openapi.json` + `frontend/src/lib/api/schema.d.ts` (only if a schema must change; tell the coordinator, who forwards it to L5), `scripts/set_passphrase.py`, `scripts/bench_search.py`, `tests/unit/test_{fusion,moments,cursor,ask_prompt,ask_service,portal_routes,log_redaction}.py`, `tests/db/test_{reader,query_plans}.py` (pending wave) | ruff, mypy, unit tests, `export_openapi --check` |
| **L5 `web`** | `frontend/src/routes/{search,ask,signin,status}/**`, `frontend/src/routes/moment/[asset]/**`, `frontend/src/routes/v1/{search,ask,assets,session,index}/**`, `frontend/src/hooks.server.ts`, `frontend/src/lib/components/portal/**`, `frontend/src/lib/portal/**` (pure TS: marks, SSE reader, query state), `frontend/src/lib/server/api.ts`, `frontend/src/routes/+page.svelte` and `frontend/src/lib/components/SearchBox.svelte` (Home integration only), `frontend/svelte.config.js` (CSP), `frontend/package.json` + lock (`eventsource-parser`, `vitest`; install in the worktree), `frontend/src/lib/portal/*.test.ts`, `tests/e2e/test_portal.py` (pending wave) | `npm run check`, `lint`, `format:check`, `types:check`, `knip`, `build`, `vitest run`; a look in the browser (`DISPLAY=:11`) against `vite dev` with mocked server loads |
| **L6 `ops-docs`** | `docker-compose.yaml`, `docker-compose.test.yaml`, `docker-compose.e2e.yaml`, `docker/postgres/Dockerfile`, `backend/Dockerfile` (entrypoints for worker, beat, migrate), `tests/fakes/{app.py,llm.py,Dockerfile}`, `scripts/{make_secrets.sh,test_db.sh,wave.sh,docs_reference.py}`, `scripts/e2e.sh` (extend for the overlay), `.env.example`, `.gitignore` (`secrets/`), `.pre-commit-config.yaml` (`docs-reference-current`, `alembic-heads`, docs-site build), `.github/workflows/docs.yml`, `docs-site/**`, `README.md`, `CHANGELOG.md` | shellcheck, shfmt, actionlint, `check_actions_pinned.py`, `docker compose config -q` for each file (no `up`), `cd docs-site && npm ci && npm run build`, markdownlint |

Dependencies: all wave-1 lanes start from merged wave 0 and import only wave-0 Protocols and models. `tests/fakes/app.py`
(L6) imports `build_app()` from L1's and L2's fakes by the names above. Docs (L6) are written from this plan and the
contract; the wave's `docs-vs-code` and `docs-reference-current` hooks catch drift.

Merge order into `int/portal-v1` (`git merge --no-ff`): L2, L1, L3, L4, L6, L5; guards after each merge.

### The coordinator's single test wave (on the merged `int/portal-v1`)

Run in the background, one notification each (`scripts/wave.sh` wraps these):

1. `.venv/bin/pre-commit run --all-files` and `--hook-stage pre-push`.
2. `.venv/bin/pytest tests/unit tests/contract -v`.
3. `scripts/test_db.sh up` → `.venv/bin/pytest tests/db -v -m db` (migrations, repositories, query plans) →
   `systemd-run --user --scope -p MemoryMax=16G nice -n 19 .venv/bin/python scripts/bench_search.py --items 1000000`
   (p95 ≤ 300 ms) → `scripts/test_db.sh down`.
4. `docker compose build` → `scripts/release/trivy_gate.sh opensuite-api:dev opensuite-web:dev opensuite-postgres:dev`.
5. `scripts/e2e.sh` (compose + e2e overlay; Playwright at 1440 and 430; screenshots).
6. With the owner's secrets in place: `docker compose up -d` (real producers), `scripts/check_producers_live.py`, watch
   the first sync in `/status`, open the portal in a browser on `DISPLAY=:11`, ask one question with Glimmer up and
   one with it down.

Reds go back to the one lane that owns the file. Green: merge `int/portal-v1` into `main` with `--no-ff`, annotated
tag `v0.2.0` only if the owner wants a release; an Opus reviewer checks the test and CI pipeline for duplicate runs
and rebuilds at this exit. Cleanup in the same turn: worktrees, lane branches, `.claude/tmp/`, test stack volumes.

## 18. Owner decisions needed

**Decided by the owner, 2026-12-22 (23:45 local):** (1) household sign-in for search and ask, Home stays open;
(2) yes, the `opensuite-reader` OpenTranscribe account; (3) only libraries a person gives a key; (5) English,
`bge-small-en-v1.5` on the CPU. Decided by the coordinator: (4) Postgres in the named volume `opensuite_pgdata`
(Docker's data root on this host is the local RAID, not the root disk), overridable with `OPENSUITE_DATA_DIR`;
(6) OpenAudio's agent was told (relay 20261223-044229938-e3b9); v1 binds nothing new to 0.0.0.0 and reads only GETs.
The Hearth tool `opensuite` (lane L1) also carries `list_apps`, from Home's `GET /v1/apps`, so Hearth has one
OpenSuite tool, not two.

1. **[D] Who may use the portal:** household passphrase sign-in for search and ask [R] (Home stays open), knowing
   every signed-in person sees all indexed recordings and photos until P2 per-person access; or open on the LAN like Home.
2. **[D] OpenTranscribe reader:** a dedicated `opensuite-reader` OT account that each adult shares recordings with [R]
   (no owner password); the alternative, a read-only role on OT's database, is a flagged last resort and not planned.
3. **[D] OpenProcessor libraries** to index; each person creates their key (`library.read` + `curation.read`, expiry).
4. **[D] Data folder** `OPENSUITE_DATA_DIR` for Postgres (on `/mnt/nvm`, not the root disk) and the model folder on the NAS.
5. **[D] Embedding language:** English `bge-small-en-v1.5` [R] or multilingual `multilingual-e5-small`.
6. **[D] OpenAudio security:** its API is open (deletes included) on 0.0.0.0; ask its agent to add auth now or accept until P2.

## 19. As built in wave 0 (read this before a wave-1 lane)

Contracts are the Protocols and dataclasses in `portal/{index,embed,sync,search,ask,auth}/__init__.py`,
`portal/producers/{base,models}.py` and `portal/schemas.py`. No wave-1 lane owns those files: ask the coordinator
before changing one.

Factories the other side loads by name:

- each adapter module: `create_adapters(settings) -> list[ProducerAdapter]`, one per account (L1, L2);
- `portal/embed/fastembed_embedder.py`: `create_embedder(settings) -> Embedder` (L3, used by L4);
- each fake: `tests.fakes.<app>.build_app()` (L1, L2, used by L6).

Adapters (L1, L2):

- `enumerate(known_groups)` yields `AssetRef`, and `GroupRef` per group (OpenProcessor buckets; `skipped=True` when
  the count is unchanged). `fetch(ref)` must work from `external_id` and `kind` alone (rolling refresh).
- `media()` (new) gives the preview's player URL as an `AppPath`; `thumbnail()` raises `ProducerNotFound` if none.
- Raise `AssetSkipped` for a pending redaction; `ProducerNotFound` is a 404.
- Use `ProducerHttp(url, Bounds(...))`: identifiers go in `path={...}`, never in the template (templates are logged). A JSON array
  needs a `RootModel`. A producer-given absolute URL must be reduced to its path (other origins are refused).
  OpenTranscribe: `post_paths=("/api/auth/login",)`, no token refresh call (sign in again).
- Emit no title track: the writer makes the `title` item from `AssetDoc.title`.

Sync and embed (L3): `asset.group_key`, `source.groups` and `source.last_full_at` carry the bucket state. Build the
engine inside the task's event loop (`db/session.py::create_engine`, with a longer `statement_timeout_ms`) and dispose
of it. Queues are `sync` and `embed`. Worker metrics are not in the API's `/metrics`.

API (L4): wire services into the `get_*` providers in `routes.py`; build adapters and the embedder there, keep them on
`app.state.portal` and append their `aclose` to `closers`. Services raise `PortalError`. Stream failures are yielded
as `AskFailed`, not raised. Build Open links with `links.app_url` and the app list. The `openai` SDK now uses
`httpx2`, so `respx` cannot fake it: pass a fake `http_client` or a fake `LlmClient`.

Web and tool (L5, L1): send `X-Forwarded-Host` (links). The web overwrites `X-Forwarded-For` with the visitor's
address on `POST /v1/session` (login limit). SSE events are `citations`, `delta`, `done`, `error`.

Ops (L6): copy `backend/alembic.ini` into the image; `migrate` is `alembic upgrade head` from its folder. Secrets are
files `/run/secrets/<name>` (or `OPENSUITE_<NAME>_FILE`). Home's `/readyz` is unchanged: the database and Redis
readiness of §9 is not built and `routes.py` of Home belongs to no lane.

Migration test: `MIGRATION_TEST_URL=postgresql+psycopg://...` pointing at a PostgreSQL 18 with VectorChord, then
`.venv/bin/pytest tests/db -m db`.

## 20. Wave result and deployment (2026-12-23)

Merged to `main` (`487cb0c` plus docs). On the merged tree: 502 unit and contract tests, 33 web unit
tests, 52 database tests, 49 browser tests at 1440 and 430, every hook in both stages and the Trivy
gate on the three images all pass.

Search speed at 1M items (`scripts/bench_search.py --items 1000000`, run at `nice 19`):

| Run | Host load (48 cores) | Median | p95 | Max |
| --- | --- | --- | --- | --- |
| before the fixes | 50–95 | 674 ms | 1941 ms | 2364 ms |
| after the fixes (latency lane) | 50–90 | 121 ms | 273 ms | 383 ms |
| wave on merged `main` | about 48 | 139 ms | 327 ms | 417 ms |

The target is p95 ≤ 300 ms. The two runs after the fixes sit either side of it on a host whose cores
are all busy with other projects, so the target is **not proven**: rerun the bench when the load is
low before calling it met. Recall of the sized vector index is unmeasured: the bench's random vectors
cannot judge it, and the live index is far below the 100 000 rows where sizing starts.

Deployed from `main` with `docker compose up -d --build` on 2026-12-23. OpenAudio is indexed (223
recordings, 592 lines); OpenTranscribe, OpenProcessor and sign-in wait for the owner steps in
`docs-site/docs/getting-started/first-run.md`.
