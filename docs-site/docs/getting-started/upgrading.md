---
sidebar_position: 5
---

# Upgrading

1. Make a [backup](../operations/backup-restore.md).
2. Update the code, then compare `.env.example` with your `.env` for new settings.
3. Run:

```bash
docker compose up -d --build
docker compose logs migrate
```

`migrate` applies the database changes before the API, the worker and the scheduler start. If it
fails, those three stay stopped and its log says why.

The index is a copy of what the apps hold. If it is ever beyond repair, delete the database volume
and let it synchronise again; no media is lost.
