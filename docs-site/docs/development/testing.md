---
sidebar_position: 2
---

# Testing

| Tier | Needs | Run |
| --- | --- | --- |
| Unit and contract | nothing | `.venv/bin/pytest` |
| Database, query plans | Docker | `scripts/wave.sh db` |
| Shared database server | Docker | `scripts/wave.sh platform` |
| Browser | Docker, Chromium, the embedding weights | `scripts/e2e.sh` |
| Images | Docker, Trivy | `scripts/wave.sh images` |

`scripts/wave.sh all` runs the hooks and every tier. `scripts/db_stack.sh up` starts a throw-away
database on port 5575 and Redis on 5576 and prints the variables the tests read.

The browser tests run the real images against fake apps and a fake model
(`docker-compose.e2e.yaml`, `tests/fakes/`) with their own secrets, data and network. They do not
touch your running stack.

A new test is watched failing before the change that makes it pass.
