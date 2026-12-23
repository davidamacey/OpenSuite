---
sidebar_position: 3
---

# GPU and CPU

OpenSuite uses no GPU. Embeddings are computed on the CPU, by the worker for the index and by the
API for each search.

- `OPENSUITE_WORKER_CPUS` caps the worker; `OPENSUITE_EMBED_THREADS` and
  `OPENSUITE_EMBED_BATCH` set how it embeds. The worker runs at a lower priority.
- The first pass over a large library keeps those CPUs busy for a while.

Only Ask needs a GPU, and it belongs to whatever serves the model. OpenSuite never starts, stops or
reconfigures it, and sends it at most `OPENSUITE_ASK_CONCURRENCY` requests at once from each API
process.

Container limits are in `docker-compose.yaml`: database 4 GB, worker 4 GB, API 2 GB, and well under
1 GB for each of the others.
