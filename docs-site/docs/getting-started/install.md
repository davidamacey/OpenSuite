---
sidebar_position: 1
---

# Install

## What you need

- A Linux server with Docker and the Compose plugin.
- Python 3.12 on the host, for the helper scripts.
- `curl`, `git` and `sha256sum` on the host, for fetching the embedding model.
- A folder for the embedding model, readable by the containers: `/mnt/nas/ai/models/opensuite` by
  default, or the one you name in `OPENSUITE_MODELS_DIR`. Create it yourself.
- An existing Docker network on which the apps and the model server can be reached. The default
  name is Hearth's, `run_openwebui_oi_net`; `OPENSUITE_HEARTH_NETWORK` changes it. Without Hearth,
  create any network with `docker network create` and put its name there.
- Disk space for the database. A large household library (about 2000 hours of recordings) comes to
  roughly 1.2 million indexed items.

No GPU is needed: embeddings run on the CPU. Ask needs a language model server with an
OpenAI-compatible API, and search works without it.

## Get the code

```bash
git clone https://github.com/davidamacey/OpenSuite.git
cd OpenSuite
cp .env.example .env
python3 -m venv .venv && .venv/bin/pip install -r backend/requirements.txt
```

The virtual environment is only for the helper scripts on the host. The services run in containers.

## Published images or your own build

`docker compose up -d --build` builds the images from the code you cloned. To run the images of a
release from Docker Hub instead, add to `.env`:

```text
COMPOSE_FILE=docker-compose.yaml:docker-compose.prod.yml
IMAGE_TAG=0.1.0
```

Then start with `docker compose up -d`, without `--build`. If you have a
`docker-compose.override.yaml`, add it to the end of `COMPOSE_FILE`.

Continue with [first run](first-run.md).
