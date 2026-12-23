---
sidebar_position: 6
---

# Security

## Read this first

OpenSuite has **one household sign-in and no per-person permissions**. Everybody who knows the
passphrase can find everything that the reader credentials can see: every shared recording, every
library with a key, and everything in OpenAudio. Connect only what every such person may see.

## Network

- Only the web server can be made reachable beyond the server itself (`OPENSUITE_BIND`). The API
  listens on the loopback address and on the shared Docker network. The database and Redis publish
  no port.
- Plain HTTP: meant for a home network or a VPN. Never forward it to the internet.
- No cross-origin access is allowed, and the pages load nothing from elsewhere.

## What leaves your server

With the default answering model, Claude, every Ask question is sent to Anthropic's API together with
the matching moments: titles, dates, times, speaker or person names and the text around each moment.
With it go today's date, the place of your cameras and, for a question about the cameras or the
latest, their names and the times of their latest pictures.
No audio, pictures or video are sent. Search and Home send nothing to Anthropic. To keep Ask on your
server, set `OPENSUITE_LLM_PROVIDER=openai` and point `OPENSUITE_LLM_URL` at a local model.

## Who may call what

| Caller | May use |
| --- | --- |
| Anyone who reaches the page | Home, the app list and health checks |
| A signed-in person | Search, Ask, previews, thumbnails, camera pictures, index status |
| The Open WebUI tool (token) | Search, asset context and Ask; read only |

The passphrase is stored as an Argon2 hash. Sessions are random tokens, stored hashed, in an
`HttpOnly`, `SameSite=Strict` cookie. Sign-in attempts are limited.
`OPENSUITE_REQUIRE_SIGNIN=false` removes the sign-in altogether; only do that on a network where
everyone may see everything, or [behind a home gate](../getting-started/first-run.md#behind-the-home-gate)
that signs people in before they reach the page. With `OPENSUITE_GATE_SECRET_FILE` the web server
refuses requests that did not come through that gate, apart from its health check; its static files
(program code and pictures, no data) are served to anyone who reaches it. The API then answers only
the web server, which shows the `web_api_token` secret, and the Open WebUI tool, which shows its
token and may only read; `/healthz` stays open.

## Credentials to the apps

- OpenTranscribe: an ordinary account made for this, never an administrator's or your own.
- OpenProcessor: a key per library with `library.read` and `curation.read` and an expiry date,
  never a service key.
- OpenAudio: none exists today. Its API is open to whoever reaches its port; that is a property of
  that app which OpenSuite cannot close. The optional `oa_token` secret is for when it can.
- Ring Detector: its `READ_TOKEN`, which only reads. Who came to the house and when becomes
  searchable by everybody who signs in, and goes to the answering model when Ask uses it.

## Content and logs

Text that comes from the apps is shown as text and given to the model as data. A transcript can
still try to steer a model, so treat answers as a pointer to check, not as fact.

Logs hold no headers, tokens, query strings, search text or transcript text.

## Containers

Read-only root filesystems, no new privileges, all capabilities dropped (the database keeps the few
its start needs), resource limits, and no process serving requests runs as root.

## Reporting a problem

Open a private security advisory on the project's repository rather than a public issue.
