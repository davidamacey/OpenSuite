---
sidebar_position: 2
---

# API reference

This page is generated from `contracts/openapi.json` by `scripts/docs_reference.py`. Do not edit it.

Every route of the API, version 0.1.0. The wire format is in
`contracts/openapi.json`. The browser only talks to the web server, which passes calls
on.
Who may call a route is described on the [security page](../architecture/security.md).

| Method | Path | What it does | Query parameters |
| --- | --- | --- | --- |
| GET | `/healthz` | The process answers. | none |
| GET | `/readyz` | Every app has been checked once and the checking loop is still running. | none |
| GET | `/v1/apps` | The apps, their last status and a link for this visitor. | none |
| POST | `/v1/ask` | Answer a question from the archive, with numbered citations, as server-sent events. | none |
| GET | `/v1/assets/{asset}/context` | An asset's lines around one time, and how to play or open it. | `t` (optional), `span` (optional) |
| GET | `/v1/assets/{asset}/thumbnail` | A small picture, fetched from the app that has it. | none |
| GET | `/v1/cameras` | The cameras' latest pictures and the newest events, when the words ask for them. | `q`, `app` (optional) |
| GET | `/v1/cameras/{camera}/picture` | A camera's picture in full, fetched from the detector: an event's poster or a snapshot. | `event` (optional) |
| GET | `/v1/index/status` | Each account's last synchronisation. | none |
| GET | `/v1/search` | Moments that match, across the apps. | `kind` (optional), `app` (optional), `from` (optional), `to` (optional), `speaker` (optional), `q`, `cursor` (optional), `limit` (optional) |
| POST | `/v1/session` | Exchange the household passphrase for a session token. | none |
| DELETE | `/v1/session` | End the session. | none |
