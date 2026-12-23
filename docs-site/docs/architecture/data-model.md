---
sidebar_position: 2
---

# Data model

| Table | Holds |
| --- | --- |
| `producer`, `source` | The apps, and each account read in them with its state and lease |
| `asset` | A recording, sound, photo or video: title, length, date, link parts, fingerprint |
| `person` | A named person of an app |
| `track` | The items of one kind from one model in an asset |
| `item` | One searchable thing: text, label, speaker, person, start and end |
| `item_embedding`, `embed_model` | The text vectors and the model that made them |
| `sync_run` | A record of each pass; those older than 30 days are deleted daily at 03:30 UTC |

Rows use integer keys inside the database; only public identifiers leave the backend. Deleting is
real: an asset that is gone from its app is removed with its items and vectors.

`item` has a full-text index, and `item_embedding` a VectorChord index for cosine distance.
