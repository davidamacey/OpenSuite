---
sidebar_position: 2
---

# Monitoring

- **Status page**: for each account, the last synchronisation, the number of items and its state.

  | State | Meaning |
  | --- | --- |
  | Up to date | The last pass worked |
  | Not synced yet | No pass has finished |
  | Trying again later | The app did not answer; the wait grows up to 15 minutes |
  | Sign-in refused | The credential was rejected; it is not retried until you fix it |
  | Paused to protect the index | A pass would have removed too much |

- **Containers**: `docker compose ps` shows the health of each service.
- **Logs**: `docker compose logs -f worker api`. Requests to apps are logged as method, path
  template, status and time, without query text, headers or content. Each log is capped at three
  files of 10 MB.
- **Metrics**: Prometheus counters of the API at `http://127.0.0.1:5574/metrics`, from the server
  only.
  Behind a [home gate](../getting-started/first-run.md#behind-the-home-gate) they need the
  `X-Web-Token` header with the content of `secrets/web_api_token`.
