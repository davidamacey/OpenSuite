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

## Very common words

Ranking a match means reading it, and a word found in a large share of the library has a great many
matches: at 1 million items a word in half of them took 1.5 s to rank. So only the newest 10 000
matches of a word are ranked (the newest indexed). A word with fewer matches is ranked in full. The
subset is the same each time, so paging stays consistent; an older line with a very common word is
still found by the other words of the search and by meaning. Measured at 1 million items, the word
search then takes at most about 180 ms.

## The vector index

The text vectors live in a VectorChord `vchordrq` index that splits them into lists and searches
only the nearest few. How many lists suit a table depends on its size
([VectorChord's sizing](https://vchord.pgsty.com/docs/vchord/usage/indexing/)): one list under
`OPENSUITE_VECTOR_INDEX_MIN_ROWS` (100 000) vectors, then one per
`OPENSUITE_VECTOR_INDEX_ROWS_PER_LIST` (500) up to 2 million, and 4 x the square root above. The
lists are learnt from the vectors present when the index is built, so the `maintenance` service
checks every hour (not while embeddings are being made) and, when the lists are off by a factor of
two, builds a new index beside the old one and swaps it in. Search keeps working throughout; the
swap waits at most a few seconds for running searches. Measured on 1 million synthetic vectors:
the rebuild took about 5 minutes on 4 database threads (`OPENSUITE_VECTOR_INDEX_BUILD_THREADS`),
and the vector search went from about 270 ms to about 50 ms.

Paging uses a signed cursor, not an offset. A cursor that was changed, or that belongs to another
search, is refused.
