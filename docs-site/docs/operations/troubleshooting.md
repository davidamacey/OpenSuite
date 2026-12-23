---
sidebar_position: 4
---

# Troubleshooting

Start with `docker compose ps` and `docker compose logs --tail 100 SERVICE`.

| Symptom | Likely cause and fix |
| --- | --- |
| Search or the worker reports no embedding weights | Run `scripts/fetch_embed_model.sh`; `OPENSUITE_EMBED_REVISION` should be empty unless you fetched another revision. |
| `up` says a bind source path does not exist | `secrets/` or the models folder is missing. Run `scripts/make_secrets.sh` and `scripts/fetch_embed_model.sh`. |
| `up` says the network was declared as external but could not be found | Set `OPENSUITE_HEARTH_NETWORK` to a network that exists. |
| A service stops with "cannot read" and a secret name | The file belongs to another user. Set `OPENSUITE_UID` and `OPENSUITE_GID`. |
| A service stops with "the file of secret ... is empty" | Fill the file or delete it. |
| Signing in answers "Cross-site POST form submissions are forbidden" | `ORIGIN` is not the address in your browser. |
| Signing in says too many tries | Five tries a minute per device are allowed. Wait. |
| Status shows **Sign-in refused** | Wrong password or an expired key. See the app's page under Connecting the apps. |
| Status shows **Trying again later** | The app is down, or its address is wrong from inside a container. |
| Status shows **Paused to protect the index** | Shares or a key's project changed and much content vanished. Restore access. If the removal is meant, raise `OPENSUITE_SYNC_MAX_DELETE_FRACTION` for one pass, then set it back. |
| An app is missing from Status | OpenTranscribe needs `OPENSUITE_OT_USERNAME`; an OpenProcessor library needs its key file; Ring Detector needs `secrets/ring_read_token`. The worker's log names what is not set. |
| Search finds nothing new | Look at the Status page and `docker compose logs worker beat`. |
| "The index is busy" | The database is overloaded or down: check `docker compose ps postgres`. |
| A search for one very common word misses an old line | Only the newest 10 000 lines with a word are ranked by it (see [Search and ranking](../architecture/search-and-ranking.md#very-common-words)). Add a rarer word. |
| Ask says the answering model is not available | With Claude: is `secrets/llm_api_key` there, and is the key still valid? Restart `api` after changing it; its log gives the reason. With `OPENSUITE_LLM_PROVIDER=openai`: the model server is off. |
| No preview for OpenAudio sounds | Expected while `secrets/oa_token` is set; see [OpenAudio](../apps/openaudio.md#a-read-token-later). |
| A result has no Open link | The app is not in `config/apps.yaml` under the expected `id`. |
| A database folder set by `OPENSUITE_DATA_DIR` is refused | The folder must be enterable by other users (mode 755). |
