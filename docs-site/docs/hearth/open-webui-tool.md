---
sidebar_position: 1
---

# Open WebUI tool

`integrations/openwebui/opensuite_tools.py` lets a model in Open WebUI search your archive and list
your apps. It is read only.

| Method | What it does |
| --- | --- |
| `search_archive(query, kind, app, date_from, date_to, limit)` | Numbered moments with app, title, date, time, speaker, snippet and a link that opens the app at that second |
| `list_apps(name)` | Which apps are on the Home page, whether each is up and the link that opens it |

Each moment is also sent to the chat as a citation.

## Install

With Hearth, the file is copied into Hearth's tools and installed by its configure script with the
tool id `opensuite`, offered to the family group only. By hand, in Open WebUI: **Workspace >
Tools**, add a tool, paste the file, then fill in its valves:

| Valve | Value |
| --- | --- |
| `api_url` | `http://opensuite-api:8000` (the API's name on the shared Docker network) |
| `public_host` | The host name people type to reach the server, used in links. Empty: no links |
| `token` | The content of `secrets-hearth/tool_token` |
| `timeout_s` | 20 |
| `max_results` | 8 |

## Who sees what

Anyone who can use the tool can find everything in the index, whoever it belongs to. Give it only to
the people who may see all of it.
