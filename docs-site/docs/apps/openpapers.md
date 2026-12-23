---
sidebar_position: 5
---

# OpenPapers

OpenPapers keeps the household's documents: letters, bills, manuals, scans and e-mails. OpenSuite
indexes only the documents the whole family may see; a document someone keeps private, or marks
sensitive, never reaches the index. Each passage is indexed with its page and where it is on that
page, so a result says which page it is on.

## One-time setup

1. In OpenPapers, make the feed token (principal `opensuite`, scope `suite:feed`) straight into
   OpenSuite's secrets folder ([secrets](../getting-started/secrets.md)); OpenPapers writes the file
   with mode 600 and never prints the token:

   ```bash
   docker compose exec api python scripts/make_service_token.py create opensuite --out <file>
   ```

2. Put OpenPapers' API on the shared network, where it answers as `openpapers-api`
   (`OPENPAPERS_HEARTH_NETWORK` in OpenPapers). If it is elsewhere, set `OPENSUITE_PAPERS_URL`.
3. If `.env` has its own `OPENSUITE_ENABLED_PRODUCERS`, add `openpapers` to it.
4. Add OpenPapers to `config/apps.yaml` (see `config/apps.example.yaml`) so that **Open** knows its
   address.
5. Recreate the containers: `docker compose up -d --build`.

While `secrets/papers_token` is missing OpenPapers is not read, and nothing else is affected.

## How it behaves

- **Documents** in the kind chips finds passages of documents; text read from a scan also counts as
  **Text**.
- **Open** goes to the document in OpenPapers' viewer, which asks the person to sign in.
- A document that is deleted, or stops being shared with the family, leaves the index at the next
  pass.
- OpenPapers' own search is not asked: its passages are already in OpenSuite's index.
