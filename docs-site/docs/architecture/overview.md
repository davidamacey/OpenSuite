---
sidebar_position: 1
---

# Architecture

```mermaid
flowchart LR
  B[Browser] --> W[web: SvelteKit]
  W -->|server side| A[api: FastAPI]
  T[Open WebUI tool] -->|tool token| A
  A --> PG[(Postgres + VectorChord)]
  A --> R[(Redis)]
  A -->|Ask, streamed| G[model server]
  A -->|live search, thumbnails| P[the apps]
  BEAT[beat] --> R
  WK[worker: sync and embed] --> R
  WK --> PG
  WK -->|reads only| P
```

| Service | Port | What it is |
| --- | --- | --- |
| `web` | 5573 (`OPENSUITE_BIND`) | The pages. The only service that may listen beyond the server |
| `api` | 5574, loopback only | The API; also `opensuite-api:8000` on the shared network |
| `worker` | none | Celery: synchronisation and embeddings |
| `beat` | none | Celery's scheduler |
| `maintenance` | none | Celery, one slot: rebuilds the vector index when the library outgrows it |
| `migrate` | none | Applies the database changes, then exits |
| `postgres` | none | PostgreSQL 18 with pgvector and VectorChord |
| `redis` | none | Job queue, sessions, sign-in limits, cached query vectors |

One backend image runs `api`, `worker`, `maintenance`, `beat` and `migrate`.

Each app is read through one adapter that turns its answers into the same internal shapes: assets,
tracks, items and people. When an app offers a change feed of its own, only its adapter changes.
