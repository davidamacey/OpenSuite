---
sidebar_position: 4
---

# Parallel work

The portal was built in lanes: a first lane fixed the contracts (the `Protocol` classes, the wire
models and the database schema), and later lanes each owned their own files and implemented one
side. The plan in `docs/design/01_portal_v1_plan.md` records the split.

For parallel changes, give each branch its own files and its own worktree, keep checks in a branch
light, merge with merge commits and run `scripts/wave.sh` once on the merged tree.
