---
sidebar_position: 1
---

# Configuration reference

This page is generated from the settings classes and `.env.example` by `scripts/docs_reference.py`. Do not edit it.

Non-secret settings go in `.env` next to `docker-compose.yaml`. An empty value means the
default. Secrets are files (see [secrets](../getting-started/secrets.md)).

## Web page and Home

| Variable | Default | Type | Meaning |
| --- | --- | --- | --- |
| `OPENSUITE_BIND` | `127.0.0.1` | text | Address the web page listens on. 127.0.0.1 is only this server; set the server's home-network address to open the page from a phone. |
| `ORIGIN` | `http://127.0.0.1:5573` | text | The address people type to open the page, with scheme and port. Signing in is refused from any other origin, so change it together with OPENSUITE_BIND. |
| `OPENSUITE_PROBE_HOST` | `host.docker.internal` | text | Address the API container checks the apps on. Apps that listen only on the home-network address are not reachable through host.docker.internal: put that address here. |
| `OPENSUITE_CONFIG_DIR` | `config` | path | Folder of apps.yaml. In Docker it is always the mounted ./config; this is for runs without Docker. |
| `OPENSUITE_PROBE_INTERVAL_S` | `30` | number | Seconds between two checks of an app. |
| `OPENSUITE_PROBE_TIMEOUT_S` | `3` | number | Seconds an app has to answer a check. |
| `OPENSUITE_SLOW_AFTER_S` | `1.5` | number | Seconds after which an answer counts as slow. |
| `OPENSUITE_PROBE_CONCURRENCY` | `8` | whole number | How many apps are checked at the same time. |
| `OPENSUITE_LOG_LEVEL` | `INFO` | `DEBUG` or `INFO` or `WARNING` or `ERROR` | Log level of the portal: DEBUG, INFO, WARNING or ERROR. |

## Folders, users and networks

| Variable | Default | Type | Meaning |
| --- | --- | --- | --- |
| `OPENSUITE_DATA_DIR` | empty | text | Host folder for the Postgres data. Empty: the Docker named volume opensuite_pgdata. |
| `OPENSUITE_MODELS_DIR` | `/mnt/nas/ai/models/opensuite` | path | Host folder with the embedding weights, mounted read-only. |
| `OPENSUITE_SECRETS_DIR` | `./secrets` | text | Host folder with the secret files, mounted read-only. |
| `OPENSUITE_UID` | `1000` | whole number | User and group the backend containers (and, behind a gate, the web container) run as: the owner of the secret files (`id -u`, `id -g`). |
| `OPENSUITE_GID` | `1000` | whole number | User and group the backend containers (and, behind a gate, the web container) run as: the owner of the secret files (`id -u`, `id -g`). |
| `OPENSUITE_HEARTH_NETWORK` | `run_openwebui_oi_net` | text | Existing Docker network of Hearth, where Glimmer, OpenTranscribe and OpenProcessor are. |

## Database and Redis

| Variable | Default | Type | Meaning |
| --- | --- | --- | --- |
| `OPENSUITE_DB_HOST` | `opensuite-postgres` | text | Postgres host name. |
| `OPENSUITE_DB_PORT` | `5432` | whole number | Postgres port. |
| `OPENSUITE_DB_NAME` | `opensuite` | text | Database name. Set it before the first start. |
| `OPENSUITE_DB_USER` | `opensuite` | text | Database user. Set it before the first start. |
| `OPENSUITE_DB_POOL_SIZE` | `10` | whole number | Connections each process may hold. |
| `OPENSUITE_DB_POOL_TIMEOUT_S` | `2` | number | Seconds a request waits for a free connection before it is refused. |
| `OPENSUITE_DB_STATEMENT_TIMEOUT_MS` | `2000` | whole number | Longest a query of a request may run, in milliseconds. |
| `OPENSUITE_REDIS_URL` | `redis://opensuite-redis:6379/0` | URL | Redis of the job queue. |
| `OPENSUITE_SESSION_REDIS_DB` | `1` | whole number | Redis database number for sessions, sign-in limits and cached query vectors. |

## Sign-in

| Variable | Default | Type | Meaning |
| --- | --- | --- | --- |
| `OPENSUITE_REQUIRE_SIGNIN` | `true` | true or false | Ask for the household passphrase on every portal page. Home stays open either way. |
| `OPENSUITE_SESSION_MAX_AGE_S` | `2592000` | whole number | Seconds a sign-in lasts (30 days). |

## Behind a home sign-in gate

| Variable | Default | Type | Meaning |
| --- | --- | --- | --- |
| `OPENSUITE_GATE_DOMAIN` | empty | text | Domain of the household's gate, such as home.example.org: the page is served over HTTPS as suite.&#60;this&#62;. Read only with docker-compose.gate.yaml, which needs it. |
| `OPENSUITE_GATE_SECRET_FILE` | empty | text | File with the secret the gate sends in the X-Gate-Secret header, on this server, mode 600 and at least 32 characters. docker-compose.gate.yaml needs it: the page then refuses any other request, and the API answers only the web server and the Hearth tool. |
| `OPENSUITE_SIGNOUT_URL` | empty | text | Address of the gate's sign-out page; a "Sign out" link to it shows in the header. Empty: no link. When this is empty, docker-compose.gate.yaml uses /logout on auth.&#60;OPENSUITE_GATE_DOMAIN&#62;. |

## Embeddings

| Variable | Default | Type | Meaning |
| --- | --- | --- | --- |
| `OPENSUITE_EMBED_MODEL` | `BAAI/bge-small-en-v1.5` | text | Text embedding model. |
| `OPENSUITE_EMBED_REVISION` | empty | text | Commit of the model weights: the folder name under the models folder. Empty: the revision that scripts/fetch_embed_model.sh downloads. |
| `OPENSUITE_EMBED_THREADS` | `4` | whole number | CPU threads one embedding batch uses. |
| `OPENSUITE_EMBED_BATCH` | `256` | whole number | Texts embedded in one batch. |
| `OPENSUITE_WORKER_CPUS` | `4` | whole number | CPU limit of the worker container. |

## Vector index

| Variable | Default | Type | Meaning |
| --- | --- | --- | --- |
| `OPENSUITE_VECTOR_INDEX_MIN_ROWS` | `100000` | whole number | The vector index is built again when its table outgrows it (checked hourly): one list below this many vectors. |
| `OPENSUITE_VECTOR_INDEX_ROWS_PER_LIST` | `500` | whole number | Vectors per list from the number above up to 2 million (VectorChord's rows / 500). |
| `OPENSUITE_VECTOR_INDEX_BUILD_THREADS` | `2` | whole number | Database CPU threads the rebuild uses; at 1 million vectors 4 threads took about 5 minutes. |

## Synchronisation

| Variable | Default | Type | Meaning |
| --- | --- | --- | --- |
| `OPENSUITE_ENABLED_PRODUCERS` | `opentranscribe,openaudio,openprocessor,ring-detector,openpapers` | comma-separated list | Apps to index, comma separated: opentranscribe, openaudio, openprocessor, ring-detector, openpapers. |
| `OPENSUITE_SYNC_INTERVAL_S` | `120` | whole number | Seconds between two passes over an account. |
| `OPENSUITE_SYNC_REFRESH_PER_PASS` | `25` | whole number | Assets fetched again per pass, oldest first, to catch edits that no listing shows. |
| `OPENSUITE_SYNC_FULL_EVERY_S` | `86400` | whole number | Seconds between two full passes over OpenProcessor's timeline. |
| `OPENSUITE_SYNC_BACKOFF_MAX_S` | `900` | whole number | Longest wait, in seconds, before a failing account is tried again. |
| `OPENSUITE_SYNC_MAX_DELETE_FRACTION` | `0.2` | number | A pass that would delete more than this share of an account's assets deletes nothing. |
| `OPENSUITE_SYNC_DELETE_FLOOR` | `3` | whole number | The guard above never stops a pass that deletes this many assets or fewer, so an account that holds no more than this can be emptied. |
| `OPENSUITE_MAX_RESPONSE_BYTES` | `8388608` | whole number | Largest answer read from an app, in bytes. |

## OpenTranscribe

| Variable | Default | Type | Meaning |
| --- | --- | --- | --- |
| `OPENSUITE_OT_MODE` | `current` | `current` | Which interface is read; only "current" exists. |
| `OPENSUITE_OT_URL` | `http://opentranscribe-api:8080/` | URL | Address of its API. |
| `OPENSUITE_OT_USERNAME` | empty | text | Optional: login of the reader account. Empty: OpenTranscribe is not read. With a login, the secret file ot_password is required. |
| `OPENSUITE_OT_TIMEOUT_S` | `15` | number | Seconds to wait for an answer. |
| `OPENSUITE_OT_MAX_RPS` | `5` | number | Most requests per second. |

## OpenAudio

| Variable | Default | Type | Meaning |
| --- | --- | --- | --- |
| `OPENSUITE_OA_MODE` | `current` | `current` | Which interface is read; only "current" exists. |
| `OPENSUITE_OA_URL` | `http://host.docker.internal:5474/` | URL | Address of its API. |
| `OPENSUITE_OA_HOST_HEADER` | empty | text | Host header to send, when OpenAudio accepts only certain names. |
| `OPENSUITE_OA_TIMEOUT_S` | `15` | number | Seconds to wait for an answer. |
| `OPENSUITE_OA_MAX_RPS` | `5` | number | Most requests per second. |

## OpenProcessor

| Variable | Default | Type | Meaning |
| --- | --- | --- | --- |
| `OPENSUITE_OP_MODE` | `current` | `current` | Which interface is read; only "current" exists. |
| `OPENSUITE_OP_URL` | `http://openprocessor-api:4603/` | URL | Address of its API. |
| `OPENSUITE_OP_LIBRARIES` | empty | comma-separated list | Libraries to index, comma separated, each "slug:secretname" (the file secrets/&#60;secretname&#62;). |
| `OPENSUITE_OP_TIMEOUT_S` | `15` | number | Seconds to wait for an answer. |
| `OPENSUITE_OP_MAX_RPS` | `10` | number | Most requests per second. |

## Ring Detector

| Variable | Default | Type | Meaning |
| --- | --- | --- | --- |
| `OPENSUITE_RING_URL` | `http://ring-detector-api:8000/` | URL | Address of its API. It is read only while the secret file ring_read_token is there. |
| `OPENSUITE_RING_PLACE` | empty | text | What the household calls the place the cameras watch, such as "the cabin". It goes into the indexed words, so that a question can name it. Empty: only the camera's name does. |
| `OPENSUITE_RING_TIMEOUT_S` | `15` | number | Seconds to wait for an answer. |
| `OPENSUITE_RING_MAX_RPS` | `5` | number | Most requests per second. |

## OpenPapers

| Variable | Default | Type | Meaning |
| --- | --- | --- | --- |
| `OPENSUITE_PAPERS_URL` | `http://openpapers-api:8000/` | URL | Address of its API. It is read only while the secret file papers_token is there (OpenPapers' feed token: principal opensuite, scope suite:feed). Only documents the whole family may see are in its feed. |
| `OPENSUITE_PAPERS_TIMEOUT_S` | `15` | number | Seconds to wait for an answer. |
| `OPENSUITE_PAPERS_MAX_RPS` | `5` | number | Most requests per second. |

## Search

| Variable | Default | Type | Meaning |
| --- | --- | --- | --- |
| `OPENSUITE_SEARCH_CANDIDATES` | `200` | whole number | Candidates taken from each result list. |
| `OPENSUITE_RRF_K` | `60` | whole number | Constant of the reciprocal rank fusion. |
| `OPENSUITE_MERGE_GAP_S` | `5` | number | Hits this many seconds apart or closer become one moment. |
| `OPENSUITE_PAGE_SIZE` | `20` | whole number | Moments per page. |
| `OPENSUITE_LIVE_DEADLINE_MS` | `800` | whole number | Milliseconds the apps' own searches may take before the answer goes without them. |

## Ask

| Variable | Default | Type | Meaning |
| --- | --- | --- | --- |
| `OPENSUITE_LLM_PROVIDER` | `anthropic` | `anthropic` or `openai` | Who answers: anthropic (Claude, needs the secret file llm_api_key) or openai (a local OpenAI-compatible model server). |
| `OPENSUITE_LLM_URL` | `http://vllm-glimmer-gptq:8000/v1` | URL | Provider openai only: address of the local model server. OpenSuite never starts or stops it. |
| `OPENSUITE_LLM_MODEL` | empty | text | Model name. Empty: claude-haiku-5-5 with anthropic, muse-glimmer-gptq with openai. |
| `OPENSUITE_LLM_REASONING_EFFORT` | `low` | `low` or `medium` or `high` or `xhigh` | Reasoning effort: low, medium, high or xhigh. |
| `OPENSUITE_LLM_TIMEOUT_S` | `120` | number | Longest a whole answer may take, in seconds. |
| `OPENSUITE_LLM_FIRST_TOKEN_TIMEOUT_S` | `30` | number | Longest wait for the first word, in seconds. |
| `OPENSUITE_ASK_MAX_MOMENTS` | `12` | whole number | Moments given to the model for one question. |
| `OPENSUITE_ASK_CONCURRENCY` | `2` | whole number | Questions answered at the same time. |
| `OPENSUITE_TIMEZONE` | empty | text | The household's time zone, such as America/New_York: Ask reads "today" and "yesterday" by it. Empty: the containers' TZ, else UTC. |

## Published images

| Variable | Default | Type | Meaning |
| --- | --- | --- | --- |
| `IMAGE_TAG` | `latest` | text | Release of the Docker Hub images that docker-compose.prod.yml runs, such as 0.1.0. Not used by the local build. |

## Secret files

Each is a file `secrets/<name>`, read by the containers as `/run/secrets/<name>`. Outside
Docker, `OPENSUITE_<NAME>_FILE` names the file.

| File | Made by | What it is |
| --- | --- | --- |
| `db_password` | `scripts/make_secrets.sh` | Password of the Postgres role. |
| `session_secret` | `scripts/make_secrets.sh` | Key of the sign-in sessions. |
| `cursor_secret` | `scripts/make_secrets.sh` | Key that signs result-page cursors. |
| `tool_token_sha256` | `scripts/make_secrets.sh` | SHA-256 of the Open WebUI tool's token. The token itself is in `secrets-hearth/`. |
| `web_api_token` | `scripts/make_secrets.sh` | Token the web server shows the API when a sign-in gate is in front. |
| `household_passphrase_argon2` | `scripts/set_passphrase.py` | Argon2 hash of the household passphrase. |
| `ot_password` | You | Password of the OpenTranscribe reader account. |
| `llm_api_key` | You | Anthropic API key for Ask. With the provider `openai`, the model server's key, if it asks for one. |
| `op_key_<slug>` | You | Reader key of one OpenProcessor library, named in `OPENSUITE_OP_LIBRARIES`. |
| `oa_token` | You, only if needed | OpenAudio read token, once that app issues one. While it is set, previews are off. |
| `ring_read_token` | You | Ring Detector's read-only token (its `READ_TOKEN`). Without it, it is not read. |
