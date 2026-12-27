"""platform/suite-db.sh refuses a bad app name or needs file before it calls Docker at all."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from conftest import ROOT


def provision(folder: Path, *args: str) -> tuple[subprocess.CompletedProcess[str], bool]:
    """Runs the script with a `docker` that only records that it was called, and fails."""
    fake = folder / "bin"
    fake.mkdir(exist_ok=True)
    called = folder / "docker-called"
    (fake / "docker").write_text(f"#!/bin/sh\ntouch '{called}'\nexit 99\n", encoding="utf-8")
    (fake / "docker").chmod(0o755)
    done = subprocess.run(
        [str(ROOT / "platform" / "suite-db.sh"), *args],
        env=os.environ | {"PATH": f"{fake}:{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    return done, called.exists()


@pytest.mark.parametrize(
    "name", ["postgres", "public", "pg_read", "template1", "Papers", "a;drop", "a b", "x"]
)
def test_a_name_that_is_not_an_apps_is_refused(tmp_path: Path, name: str) -> None:
    done, reached_docker = provision(tmp_path, "provision", name)
    assert done.returncode == 1
    assert "not an app name" in done.stderr
    assert not reached_docker


@pytest.mark.parametrize(
    ("needs", "message"),
    [
        ("connections=4\nextension=dblink\n", "does not offer"),
        ("connections=4\nextension=postgres_fdw\n", "does not offer"),
        ("connections=4\nextension=vchord 9.0.0\n", "or newer"),
        ("connections=4\npostgres=19\n", "needs PostgreSQL 19"),
        ("connections=0\n", "takes 1 to 999"),
        ("extension=vector\n", "no connections="),
        ("connections=4\nshell=$(id)\n", "unknown key"),
        ("connections=4\nextension=$(id)\n", "not an extension name"),
    ],
)
def test_a_need_the_server_cannot_meet_is_refused(tmp_path: Path, needs: str, message: str) -> None:
    file = tmp_path / "app.needs"
    file.write_text(needs, encoding="utf-8")
    done, reached_docker = provision(tmp_path, "provision", "app", "--needs", str(file))
    assert done.returncode == 1
    assert message in done.stderr
    assert not reached_docker


def test_an_app_without_a_needs_file_is_refused(tmp_path: Path) -> None:
    done, reached_docker = provision(tmp_path, "provision", "unknown_app")
    assert done.returncode == 1
    assert "no needs file" in done.stderr
    assert not reached_docker


def test_every_shipped_needs_file_is_one_this_server_can_meet(tmp_path: Path) -> None:
    shipped = sorted((ROOT / "platform" / "apps").glob("*.needs"))
    assert shipped
    for file in shipped:
        folder = tmp_path / file.stem
        folder.mkdir()
        done, reached_docker = provision(folder, "provision", file.stem)
        # Everything about the file was accepted: the script went on to ask Docker.
        assert reached_docker, f"{file.name}: {done.stderr}"
