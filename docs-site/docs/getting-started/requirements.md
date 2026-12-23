---
sidebar_position: 0
---

# Requirements

## The server

- Linux on x86_64.
- Docker Engine 25 or newer with the Compose plugin 2.24.4 or newer (tested with Compose 5.8).
- At least 4 CPU threads: the database and the worker are each capped at 4, and Docker refuses a cap
  above what the machine has. The memory limits of all services add up to about 12 GB.
- No GPU: embeddings run on the CPU.

## Tools on the host

- Python 3.12, for the helper scripts.
- `git`, `curl` and `sha256sum`, for fetching the embedding model.

## Disk

- About 1.5 GB for the images and 65 MB for the embedding model.
- The database. A large household library (about 2000 hours of recordings) comes to roughly
  1.2 million indexed items.

## Folders and network

- A folder for the embedding model, readable by the containers: `/mnt/nas/ai/models/opensuite` by
  default, or the one you name in `OPENSUITE_MODELS_DIR`. Create it yourself.
- An existing Docker network on which the apps and the model server can be reached. The default
  name is Hearth's, `run_openwebui_oi_net`; `OPENSUITE_HEARTH_NETWORK` changes it. Without Hearth,
  create any network with `docker network create` and put its name there.

## Optional

- For Ask, an Anthropic API key (Claude, the default) or a local model server with an
  OpenAI-compatible API. Search works without either.
