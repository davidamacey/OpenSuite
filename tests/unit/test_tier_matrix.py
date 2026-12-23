from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import ROOT

GUARD = ROOT / "scripts/guards/check_tier_matrix.py"
TIERS = """
[tier.unit]
description = "Offline tests."
runs = "cd web && npm test"
needs = []
paths = ["tests/unit/**"]
markers = []
"""


def check(repo: Path, wave: str | None) -> subprocess.CompletedProcess[str]:
    """The guard on a repository with one test, one tier and this wave script."""
    files = {"scripts/guards/tiers.toml": TIERS, "tests/unit/test_one.py": ""}
    if wave is not None:
        files["scripts/wave.sh"] = wave
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text, encoding="utf-8")
    # A hook that runs the tests exports GIT_DIR and friends: they would point at this repository.
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    for command in (["git", "init", "-q"], ["git", "add", "."]):
        subprocess.run(command, cwd=repo, env=env, check=True)
    return subprocess.run(
        [sys.executable, "-B", str(GUARD)],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize(
    "line",
    ["cd web && npm test", "    (cd web && timeout 600 npm test)"],
)
def test_a_tier_the_wave_runs_passes(tmp_path: Path, line: str) -> None:
    done = check(tmp_path, f"#!/bin/bash\n{line}\n")

    assert done.returncode == 0, done.stderr


@pytest.mark.parametrize(
    "wave",
    ["#!/bin/bash\nnpm run build\n", "#!/bin/bash\n# cd web && npm test\n", None],
    ids=["other command", "comment only", "no wave script"],
)
def test_a_tier_the_wave_does_not_run_fails(tmp_path: Path, wave: str | None) -> None:
    done = check(tmp_path, wave)

    assert done.returncode == 1
    assert "tier unit: `cd web && npm test` is not run by scripts/wave.sh" in done.stderr
