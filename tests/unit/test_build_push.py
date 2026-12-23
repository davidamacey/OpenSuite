"""``scripts/release/build_push.sh`` with a fake ``docker`` and ``trivy`` on PATH."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VERSION = (ROOT / "VERSION").read_text(encoding="utf-8").strip()


def run(tmp_path: Path, *args: str, scan_fails_on: str = "") -> tuple[int, list[str]]:
    """The script's exit code and the ``docker`` calls it made."""
    log = tmp_path / "docker.log"
    log.touch()
    fakes = {
        "docker": f'#!/bin/sh\necho "$*" >> "{log}"\n',
        # The image is trivy's last argument; fail the scan of the one named.
        "trivy": '#!/bin/sh\nfor last; do :; done\n[ "$last" != "$FAILING" ]\n',
    }
    for name, body in fakes.items():
        (tmp_path / name).write_text(body, encoding="utf-8")
        (tmp_path / name).chmod(0o755)
    env = {
        **os.environ,
        "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
        "FAILING": scan_fails_on,
    }
    done = subprocess.run(
        [str(ROOT / "scripts/release/build_push.sh"), *args],
        env=env,
        capture_output=True,
        timeout=30,
        check=False,
    )
    return done.returncode, log.read_text(encoding="utf-8").splitlines()


def pushed(calls: list[str]) -> list[str]:
    return [call.removeprefix("push ") for call in calls if call.startswith("push ")]


def test_pushes_the_version_and_latest_of_every_image(tmp_path: Path) -> None:
    status, calls = run(tmp_path)

    assert status == 0
    assert pushed(calls) == [
        f"davidamacey/opensuite-{name}:{tag}"
        for name in ("api", "web", "postgres")
        for tag in (VERSION, "latest")
    ]


def test_pushes_nothing_when_the_last_image_fails_the_gate(tmp_path: Path) -> None:
    status, calls = run(tmp_path, scan_fails_on=f"davidamacey/opensuite-postgres:{VERSION}")

    assert status != 0
    assert pushed(calls) == []


def test_no_push_builds_the_named_version_only(tmp_path: Path) -> None:
    status, calls = run(tmp_path, "--no-push", "--version=9.9.9")

    assert status == 0
    assert [call for call in calls if "VERSION=9.9.9" in call] == calls
    assert len(calls) == 3
