from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from conftest import ROOT

SCAN = ROOT / "scripts/hooks/public_repo_scan.py"


def scan(tmp_path: Path, text: str) -> subprocess.CompletedProcess[str]:
    target = tmp_path / "file.txt"
    target.write_text(text, encoding="utf-8")
    return subprocess.run(
        [sys.executable, "-I", str(SCAN), str(target)], capture_output=True, text=True, check=False
    )


# Built from parts so that this file passes the scan itself.
@pytest.mark.parametrize(
    "text",
    [".".join(["192", "168", "1", "9"]), ".".join(["10", "0", "0", "5"]), "me" + "@mail.net"],
)
def test_private_addresses_and_emails_are_refused(tmp_path: Path, text: str) -> None:
    assert scan(tmp_path, f"value: {text}\n").returncode == 1


def test_loopback_and_the_docker_host_name_pass(tmp_path: Path) -> None:
    assert scan(tmp_path, "http://127.0.0.1:5573 host.docker.internal\n").returncode == 0
