---
sidebar_position: 3
---

# OpenProcessor

Indexed: named people and faces, objects, text in pictures, captions and video spans. Photo searches
also ask OpenProcessor's own image search.

## One-time setup, per library

Each person who wants their library searchable creates a key for it in their own session. Nobody's
password is shared.

1. Create an API key with a name such as `opensuite`, the scopes `library.read` and
   `curation.read` only, your library's project and an expiry date. The request is
   `POST /curation/account/api_keys` and asks you to confirm your identity again.
2. Save the key in `secrets/op_key_alex` (use your own short name; lower case, digits and `_`).
3. Add the library to `.env`: `OPENSUITE_OP_LIBRARIES=alex:op_key_alex`. The part before the colon
   is the library's slug, the part after it the file's name. Separate several with commas.
4. `docker compose up -d --force-recreate`, then look at the Status page.

`curation.read` is needed for thumbnails and object boxes.

**Never give OpenSuite a service key** of OpenProcessor: it acts as the system and reads every
library.

Put the expiry date in your calendar. When a key expires, the Status page says **Sign-in refused**
for that library: create a new key and replace the file.

## How it behaves

- Read only. Trashed items leave the timeline and then the index.
- **Open** goes to the photo or video in Cropwright, at the matching second for videos.
- Thumbnails and photo previews pass through OpenSuite. Videos are not played inside OpenSuite: the
  preview shows the poster and the Open link.
- The first synchronisation is paced; about three hours per 100 000 photos at the default rate.

## Settings

`OPENSUITE_OP_URL`, `OPENSUITE_OP_LIBRARIES`, `OPENSUITE_OP_TIMEOUT_S`, `OPENSUITE_OP_MAX_RPS`
([reference](../reference/configuration.md)).
