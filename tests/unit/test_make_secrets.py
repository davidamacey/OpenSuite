"""scripts/make_secrets.sh writes the random secrets."""

from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path

from conftest import ROOT


def run(folder: Path) -> None:
    env = os.environ | {
        "OPENSUITE_SECRETS_DIR": str(folder / "secrets"),
        "OPENSUITE_HEARTH_SECRETS_DIR": str(folder / "hearth"),
    }
    subprocess.run(
        [str(ROOT / "scripts" / "make_secrets.sh")], env=env, check=True, capture_output=True
    )


def test_the_web_servers_token_is_made_once_and_only_the_owner_reads_it(tmp_path: Path) -> None:
    run(tmp_path)
    token = tmp_path / "secrets" / "web_api_token"
    first = token.read_text(encoding="utf-8")
    assert len(first.strip()) == 64
    assert stat.S_IMODE(token.stat().st_mode) == 0o600
    run(tmp_path)
    assert token.read_text(encoding="utf-8") == first
