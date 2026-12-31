#!/usr/bin/env python3
"""New code may not fill a drive or hide where data lives (standard 19).

Counted per file and kind:

* ``tmp-path``: a fixed ``/tmp/...`` path in a script, Python file or Makefile, or mounted by a compose file. Use the
  run's own temp folder (``mktemp``, ``tempfile``, ``${TMPDIR:-/tmp}``). A path inside a container is not counted.
* ``server-path``: ``/mnt/nas`` or ``/mnt/nvm`` in a tracked file. Folders of one server belong in its private settings.
* ``data-fallback``: a compose volume whose folder setting falls back to a fixed path. A wrong setting then starts an
  empty database. Use a named volume as the default, or ``${NAME:?set it}``.
* ``rm-keeps-volumes``: ``docker rm`` without ``-v`` leaves the container's unnamed volumes behind.
* ``pytest-retention``: a pytest configuration without ``tmp_path_retention_policy``, so passed tests keep their files.
* ``pytest-temproot``: pytest is configured and no tracked file sets ``PYTEST_DEBUG_TEMPROOT`` or ``--basetemp``.

Comment lines are not counted. A line that needs one of these says why: ``storage-ok: <reason>``. A file that is about
one server is listed in ``guards.toml``: ``[storage] server_files = ["^setup/"]``.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

from _baseline import Spec, read_text, run, tracked

SCRIPT = re.compile(r"\.(sh|bash|py)$|(^|/)Makefile$")
COMPOSE = re.compile(r"(^|/)(docker-)?compose[^/]*\.ya?ml$")
CODE = re.compile(
    r"\.(sh|bash|py|ya?ml|toml|ts|js|mjs|svelte|rs|go|json|example)$|(^|/)(Makefile|[^/]*Dockerfile[^/]*)$"
)
PYTEST_CONFIG = re.compile(r"(^|/)(pyproject\.toml|pytest\.ini|tox\.ini|setup\.cfg)$")
PYTEST_SECTION = re.compile(r"^\[(tool\.pytest(\.ini_options)?|pytest|tool:pytest)\]", re.M)

COMMENT = re.compile(r"^\s*(#|//|\*)")
ALLOWED = re.compile(r"storage-ok:\s*\S")
TMP_PATH = re.compile(r"(?<![\w./}-])/tmp/[\w.${*-]")
TMP_MOUNT = re.compile(r"^\s*-\s*[\"']?/tmp/[^:]+:/|source:\s*[\"']?/tmp/")
SERVER_PATH = re.compile(r"/mnt/(nas|nvm)\b")
DATA_FALLBACK = re.compile(r"(^\s*-\s*[\"']?|source:\s*[\"']?)\$\{\w+:?-/")
DOCKER_RM = re.compile(r"\bdocker[\"',\s]+(container[\"',\s]+)?rm\b(?P<args>[^|;&)\]]*)")
VOLUME_FLAG = re.compile(r"(^|[\s\"'])(-[a-zA-Z]*v[a-zA-Z]*|--volumes)\b")
TEMPROOT = re.compile(r"PYTEST_DEBUG_TEMPROOT|--basetemp")


def line_kinds(rel: str, line: str, *, server_file: bool) -> list[str]:
    kinds = []
    if (SCRIPT.search(rel) and TMP_PATH.search(line)) or (COMPOSE.search(rel) and TMP_MOUNT.search(line)):
        kinds.append("tmp-path")
    if not server_file and SERVER_PATH.search(line):
        kinds.append("server-path")
    if COMPOSE.search(rel) and DATA_FALLBACK.search(line):
        kinds.append("data-fallback")
    if SCRIPT.search(rel) and any(not VOLUME_FLAG.search(m["args"]) for m in DOCKER_RM.finditer(line)):
        kinds.append("rm-keeps-volumes")
    return kinds


def scan(root: Path, cfg: dict[str, Any]) -> tuple[dict[str, dict[str, int]], list[str]]:
    found: dict[str, int] = {}
    broken: list[str] = []
    server_files = [re.compile(p) for p in cfg.get("storage", {}).get("server_files", [])]
    configs: list[str] = []
    temproot = False
    for rel in tracked(root, cfg):
        is_config = PYTEST_CONFIG.search(rel) is not None
        if not (CODE.search(rel) or is_config):
            continue
        text = read_text(root, rel)
        if text is None:
            broken.append(rel)
            continue
        if is_config and PYTEST_SECTION.search(text):
            configs.append(rel)
            if "tmp_path_retention_policy" not in text:
                found[f"{rel}::pytest-retention"] = 1
        server_file = any(rx.search(rel) for rx in server_files)
        for line in text.splitlines():
            if COMMENT.match(line) or ALLOWED.search(line):
                continue
            temproot = temproot or TEMPROOT.search(line) is not None
            for kind in line_kinds(rel, line, server_file=server_file):
                key = f"{rel}::{kind}"
                found[key] = found.get(key, 0) + 1
    if configs and not temproot:
        found[f"{configs[0]}::pytest-temproot"] = 1
    return {"storage": found}, broken


if __name__ == "__main__":
    sys.exit(run(__doc__, [Spec("storage", "storage problem(s)")], scan))
