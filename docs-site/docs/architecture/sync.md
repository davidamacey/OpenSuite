---
sidebar_position: 3
---

# Synchronisation

None of the apps offers a change feed, so the worker pulls. Every `OPENSUITE_SYNC_INTERVAL_S`
seconds, for each account:

1. Take a lease, so that two workers never run the same account.
2. Update people; a rename relabels that person's items.
3. List every asset and compare a fingerprint of the listing with the stored one.
4. Fetch what is new or changed; replace only the tracks that differ.
5. Fetch a few of the oldest entries again, to catch edits that no listing shows.
6. Only after a complete listing, remove what was not listed. A pass that would remove more than
   `OPENSUITE_SYNC_MAX_DELETE_FRACTION` of an account's assets, and more than
   `OPENSUITE_SYNC_DELETE_FLOOR` of them, removes nothing.
7. Record the pass.

A failing app is retried with a growing wait, up to `OPENSUITE_SYNC_BACKOFF_MAX_S`. A rejected
credential is not retried. An app that asks to wait is obeyed.

Every request is a `GET` or `HEAD` to that app's own address, paced, bounded in size and time. A
transport layer refuses anything else before it is sent; the one exception is the OpenTranscribe
sign-in.
