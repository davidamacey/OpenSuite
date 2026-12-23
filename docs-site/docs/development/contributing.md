---
sidebar_position: 1
---

# Contributing

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
(cd frontend && npm ci)
(cd docs-site && npm ci)
.venv/bin/pre-commit install
```

- Conventional commits. Hooks are never skipped.
- This repository is public: no LAN addresses, host names, e-mail addresses, personal names or
  credentials in a tracked file.
- Routes stay thin over services; SQL only in `backend/opensuite/portal/index/`; no query per row;
  cursor paging; every outbound call has a timeout; long work goes to Celery.
- The frontend renders what the API serves.

Preview these docs with `cd docs-site && npm start`.

The reference pages are generated: after changing a setting, `.env.example` or the contract, run
`.venv/bin/python scripts/docs_reference.py` and commit the result.
