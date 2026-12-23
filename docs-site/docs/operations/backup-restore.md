---
sidebar_position: 1
---

# Backup and restore

| What | Why | How |
| --- | --- | --- |
| `.env`, `config/apps.yaml`, `secrets/`, `secrets-hearth/` | Your settings; these cannot be rebuilt | Copy them somewhere safe and private |
| The database | Can be rebuilt by synchronising, which takes hours | Dump it |
| Redis | Sessions and the job queue | Nothing to keep |

## Dump and restore the database

```bash
docker compose exec -T postgres pg_dump -U opensuite -Fc opensuite > opensuite.dump

docker compose stop api worker maintenance beat
docker compose exec -T postgres pg_restore -U opensuite -d opensuite --clean --if-exists < opensuite.dump
docker compose up -d
```

The dump holds transcript text. Protect it like the recordings.

`docker compose down` keeps the database. `docker compose down -v` deletes the named volume
`opensuite_pgdata`.
