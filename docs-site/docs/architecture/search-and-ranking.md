---
sidebar_position: 4
---

# Search and ranking

Up to `OPENSUITE_SEARCH_CANDIDATES` candidates come from each of:

- full-text search over the indexed items,
- nearest text vectors (`bge-small-en-v1.5`, computed on the CPU),
- the live search of OpenAudio and OpenProcessor, for sounds and images that have no text. Both run
  together with one deadline (`OPENSUITE_LIVE_DEADLINE_MS`); a late app is named as missing.

The lists are combined by reciprocal rank fusion: each hit scores `1 / (k + rank)` per list, with
`k` set by `OPENSUITE_RRF_K`. Hits of one asset within `OPENSUITE_MERGE_GAP_S` seconds become one
moment, scored as its best hit plus a quarter of the rest, capped at twice the best.

Paging uses a signed cursor, not an offset. A cursor that was changed, or that belongs to another
search, is refused.
