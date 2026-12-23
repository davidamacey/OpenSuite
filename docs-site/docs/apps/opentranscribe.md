---
sidebar_position: 1
---

# OpenTranscribe

Indexed: what was said with its times and speakers, summaries, titles and speaker names.

This app is **optional**. While `OPENSUITE_OT_USERNAME` is empty, OpenSuite does not connect to
OpenTranscribe at all. Once it is set, the file `secrets/ot_password` is required.

## One-time setup

OpenTranscribe's service tokens cannot list or search a library, so OpenSuite signs in as an
ordinary account of its own.

1. In OpenTranscribe, create an account named for this purpose, for example `opensuite-reader`.
   Do not make it an administrator, and leave multi-factor sign-in off for this account.
2. Each adult shares the recordings they want searchable with that account. Only shared recordings
   are indexed.
3. Put the login in `.env` as `OPENSUITE_OT_USERNAME` and the password in `secrets/ot_password`
   (see [secrets](../getting-started/secrets.md)).
4. `docker compose up -d --force-recreate`, then look at the Status page.

Do not give OpenSuite your own login, and do not share with that account anything you would not want
every person in the household to read: see [security](../architecture/security.md).

## How it behaves

- Read only. The one request that is not a read is the sign-in.
- A recording with a pending redaction is left as it is until the redaction is done.
- A recording that is moved to the trash, or no longer shared, disappears from the index. If a pass
  would remove more than a fifth of the recordings at once (and more than three), nothing is removed
  and the Status page says **Paused to protect the index**: check the shares. With three recordings
  or fewer, all of them can be removed.
- Edits to speakers or summaries are not announced by OpenTranscribe. The oldest entries are
  fetched again a few at a time, so an edit shows up after a while.
- **Open** goes to the recording at the matching second.

Playing a recording inside the preview depends on the signed media address working from your
browser. If it does not, the preview shows the transcript and the Open link.

## Settings

`OPENSUITE_OT_URL`, `OPENSUITE_OT_USERNAME`, `OPENSUITE_OT_TIMEOUT_S`, `OPENSUITE_OT_MAX_RPS`
([reference](../reference/configuration.md)).
