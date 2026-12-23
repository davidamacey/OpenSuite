---
sidebar_position: 1
---

# Install

Check the [requirements](requirements.md) first.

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
