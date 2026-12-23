---
sidebar_position: 2
---

# First run

Do these once, in order.

## 1. Create the secrets

```bash
scripts/make_secrets.sh
.venv/bin/python scripts/set_passphrase.py
```

The first script writes the random secrets. The second asks for the household passphrase and keeps
only its hash (10 characters or more). [Secrets](secrets.md) lists every file.

Ask uses Claude Haiku by default: put an Anthropic API key in `secrets/llm_api_key` (create it in
the Claude Console, [platform.claude.com](https://platform.claude.com)). To use a local model instead
set `OPENSUITE_LLM_PROVIDER=openai` and `OPENSUITE_LLM_URL`/`OPENSUITE_LLM_MODEL`.

```bash
(umask 077 && cat > secrets/llm_api_key)   # paste the key, press Enter, then Ctrl-D
```

With Claude, questions and the matching moments are sent to Anthropic
([what leaves your server](../architecture/security.md#what-leaves-your-server)). Without a key,
everything else works and Ask shows the matching moments only.

## 2. Fetch the embedding model

```bash
scripts/fetch_embed_model.sh
```

It downloads one pinned revision into the models folder and checks every file against the published
checksums. It needs `curl`, `git` and `sha256sum`, and the folder must already exist: the script does
not create it, so that an unmounted share is not filled up by mistake.

The script does not read `.env`. If you changed the folder, pass it on:

```bash
OPENSUITE_MODELS_DIR=/path/to/models scripts/fetch_embed_model.sh
```

Nothing is downloaded when the containers start. The API and the worker read the folder read-only,
and the containers do not start while it is missing.

## 3. Connect the apps

Each app has its own page, because each needs something different:

- [OpenTranscribe](../apps/opentranscribe.md): a reader account that people share recordings with.
- [OpenProcessor](../apps/openprocessor.md): a read-only key per library, made by its owner.
- [OpenAudio](../apps/openaudio.md): nothing today, but read its security note.
- [Ring Detector](../apps/ring-detector.md): copy the ring detector's read token into
  `secrets/ring_read_token`.

Leave an app out with `OPENSUITE_ENABLED_PRODUCERS`. OpenTranscribe is also left out while no
`OPENSUITE_OT_USERNAME` is set, OpenProcessor while no library is listed, and Ring Detector while
`secrets/ring_read_token` is missing.

### No password at home

To let anyone who can reach the page search without signing in, skip the passphrase and put this in
`docker-compose.override.yaml` (git-ignored; Compose reads it with the main file):

```yaml
services:
  api:
    environment:
      OPENSUITE_REQUIRE_SIGNIN: "false"
  web:
    environment:
      OPENSUITE_REQUIRE_SIGNIN: "false"
```

Do this only on a network you trust: everything indexed is then open to every device on it.

## 4. Set the address

To open OpenSuite from a phone, set both lines in `.env` to the server's home-network address:

```text
OPENSUITE_BIND=SERVER_ADDRESS
ORIGIN=http://SERVER_ADDRESS:5573
```

Signing in only works from the address in `ORIGIN`.

## 5. Start

```bash
docker compose up -d --build
docker compose ps
```

`migrate` runs once, creates the database tables and exits. Open the page, sign in and look at the
**Status** page: it shows each account's last synchronisation. The first pass over a large library
takes hours; search finds what is already indexed.

## Behind the home gate

Optional. A home sign-in gate is a reverse proxy in front of all the household's apps: each person
signs in once, and every app has its own name, such as `https://suite.home.<domain>`. OpenSuite does
not include one. `docker-compose.gate.yaml` expects a gate that:

- has created the Docker network `gate_opensuite` for OpenSuite alone, one network per app, and
  joined it (start the gate before OpenSuite);
- sends `suite.home.<domain>` to the container `opensuite-web-1:3000` on that network, only after a
  sign-in;
- adds the header `X-Gate-Secret` with a secret of its own for OpenSuite to each of those requests;
- has a sign-out page at `https://auth.home.<domain>/logout`;

and names under `home.<domain>` that resolve to the server on your home network.

### 1. Turn the overlay on

Run `scripts/make_secrets.sh` again: it keeps what is there and adds `secrets/web_api_token`, which
the web server shows the API. In `.env`:

```text
OPENSUITE_GATE_DOMAIN=home.<domain>
OPENSUITE_GATE_SECRET_FILE=/path/to/the/gate/secret/for/opensuite
COMPOSE_FILE=docker-compose.yaml:docker-compose.gate.yaml
```

With published images, list `docker-compose.prod.yml` in `COMPOSE_FILE` too, and add
`docker-compose.override.yaml` if you have one.

The overlay publishes the web page on `127.0.0.1` only, so `OPENSUITE_BIND` and `ORIGIN` from `.env`
no longer apply. It sets `ORIGIN` to the gate's name, switches the household passphrase off, shows a
**Sign out** link to the gate's sign-out page and puts the web container (not the API) on
`gate_opensuite`.

The web page then answers `403` to any request without the gate's secret, apart from its health
check, so nothing that reaches it without passing the gate is served. The secret file holds at least
32 characters and belongs to `OPENSUITE_UID`; the server does not start if it cannot read it. The
app's program files and background pictures are static files with none of your data, and are served
without the secret.

The API, which stays on the Hearth network and `127.0.0.1:5574`, then answers only the web server
(with `web_api_token`) and the Hearth tool (with its token, for what it reads); everything else gets
`401`, apart from `/healthz`. So `/metrics` and `/readyz` need the web token too. The Hearth tool now
sends its token when it lists the apps: paste the new version of
`integrations/openwebui/opensuite_tools.py` into Hearth.

### 2. Give each app its address

```bash
cp config/apps.example.yaml config/apps.yaml   # unless you have one already
```

Uncomment the `open_url` and `health_url` lines, put your domain for `<domain>` and check each
container name against that app's own compose file ([the fields](configuration.md#the-list-of-apps)).

- **Every app needs an `open_url`.** The gate tells the browser to use HTTPS for
  `suite.home.<domain>` on every port, so the plain-HTTP link a card gets without one does not open.
  Add an app the gate does not serve yet to the gate first, or leave it out of `apps.yaml`.
- The API container checks the apps, and it is on no gate network, so it cannot reach another app
  that way. A `health_url` must be reachable from OpenSuite's own networks, or be the app's published
  host port (such as one on `OPENSUITE_PROBE_HOST`; a port published on `127.0.0.1` only cannot be
  reached from a container). The API is on Hearth's network already; add other apps' own networks
  under `api.networks` in `docker-compose.override.yaml`. An app it cannot reach shows **Down**.
- An app that accepts only certain host names must accept its container name, or the check of its
  `health_url` fails.

### 3. Start

```bash
docker compose up -d
docker compose restart api   # after a later change to config/apps.yaml
```

To go back, remove `docker-compose.gate.yaml` from `COMPOSE_FILE`, comment the `open_url` lines out
and run `docker compose up -d`.
