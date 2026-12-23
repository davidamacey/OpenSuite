"""Every place that states the version states the one in ``VERSION``."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

from opensuite import __version__
from opensuite.main import create_app

ROOT = Path(__file__).resolve().parents[2]
VERSION = (ROOT / "VERSION").read_text(encoding="utf-8").strip()


def test_backend_and_api_report_the_version() -> None:
    assert __version__ == VERSION
    assert create_app().version == VERSION


def test_python_project_states_the_version() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert project["project"]["version"] == VERSION


def test_node_packages_state_the_version() -> None:
    for package in ("frontend", "docs-site"):
        manifest = json.loads((ROOT / package / "package.json").read_text(encoding="utf-8"))
        lock = json.loads((ROOT / package / "package-lock.json").read_text(encoding="utf-8"))
        assert manifest["version"] == VERSION, package
        assert lock["version"] == VERSION, package
        assert lock["packages"][""]["version"] == VERSION, package
