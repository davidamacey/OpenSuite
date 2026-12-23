---
sidebar_position: 3
---

# The API contract

`contracts/openapi.json` is exported from the Pydantic models, and the frontend's types are
generated from it. A wire change does all of it in one commit:

```bash
PYTHONPATH=backend .venv/bin/python -m opensuite.export_openapi
(cd frontend && npm run types)
.venv/bin/python scripts/docs_reference.py
```

Hooks fail a commit whose contract, types or reference pages no longer match.

The [API reference](../reference/api.md) lists the routes.
