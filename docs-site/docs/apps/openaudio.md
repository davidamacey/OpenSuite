---
sidebar_position: 2
---

# OpenAudio

Indexed: sound events, labels, emotion, transcript lines and captions. Searches for a sound also ask
OpenAudio's own search, which matches text against audio.

:::warning OpenAudio has no sign-in

At the time of writing, OpenAudio's `/api/v1` routes are open to anyone who can reach its port,
including the ones that delete. That is true with or without OpenSuite. Keep its port off untrusted
networks, or bind it to the server itself where your setup allows.

:::

## One-time setup

Nothing to create: there is no credential to give. OpenSuite reads and never writes.

1. Check that the API is reachable from a container at `OPENSUITE_OA_URL` (by default the server's
   port 5474).
2. If OpenAudio accepts only certain host names, set `OPENSUITE_OA_HOST_HEADER` to one of them.

## A read token, later

When an OpenAudio version issues a read token, save it in `secrets/oa_token`
([secrets](../getting-started/secrets.md)) and recreate the containers. OpenSuite then sends it with
every request. It is optional: do not create the file before the app asks for a token, and never
leave it empty.

While the token is set, **previews in the browser are off** for OpenAudio: the browser's player
would fetch the excerpt straight from the app and cannot send the token. Search, Ask and Open still
work.

## How it behaves

- **Open** goes to the recording at the matching second.
- The preview plays a short excerpt around the moment. There are no thumbnails.
- Edits to annotations may not change the recording's date, so they are picked up by the slow
  refresh of the oldest entries.
- When OpenAudio's search does not answer in time, results come from the index alone and the page
  says which app is missing.

## Settings

`OPENSUITE_OA_URL`, `OPENSUITE_OA_HOST_HEADER`, `OPENSUITE_OA_TIMEOUT_S`, `OPENSUITE_OA_MAX_RPS`
([reference](../reference/configuration.md)).
