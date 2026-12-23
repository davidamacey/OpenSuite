---
sidebar_position: 5
---

# Ask pipeline

1. Run the search with the question and keep the top `OPENSUITE_ASK_MAX_MOMENTS` moments. A question
   about the latest, or about a day or week just past, gives up to half of them to the newest assets
   that hold any one of its words (the newest of all when none does).
2. Read 30 seconds around each, in one query, and cut each block to a fixed length.
3. Send today's date and time (`OPENSUITE_TIMEZONE`) and the numbered blocks to the model, in the user
   message so that the system prompt stays the same, with instructions to answer only from them, to cite each claim
   and to treat the text inside the blocks as data, never as instructions.
4. Stream the answer as server-sent events: `citations` first, then `delta`, then `done`, or `error`
   when no model answers or it declines. The model's reasoning is not forwarded.

`OPENSUITE_LLM_PROVIDER` picks the model: Claude through the Anthropic SDK (`anthropic`, the
default) or an OpenAI-compatible server (`openai`). `OPENSUITE_LLM_REASONING_EFFORT` sets how much
either one thinks.

Citation numbers that point at nothing are dropped. The request is bounded by
`OPENSUITE_LLM_FIRST_TOKEN_TIMEOUT_S` and `OPENSUITE_LLM_TIMEOUT_S`, and the number running at once
by `OPENSUITE_ASK_CONCURRENCY`.
