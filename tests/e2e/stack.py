"""Where the two stacks of the browser tests are and how to control the throw-away one."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from playwright.sync_api import ViewportSize

ROOT = Path(__file__).resolve().parents[2]
COMPOSE_FILE = ROOT / "tests/e2e/compose.yaml"
STUB_URL = os.environ.get("OPENSUITE_E2E_URL", "http://127.0.0.1:5593")
REAL_URL = os.environ.get("OPENSUITE_E2E_REAL_URL", "http://127.0.0.1:5573")
SCREENSHOTS = ROOT / "docs/screenshots"

DESKTOP: ViewportSize = {"width": 1440, "height": 900}
PHONE: ViewportSize = {"width": 430, "height": 932}


def compose(*args: str) -> None:
    """Run ``docker compose`` on the test stack."""
    subprocess.run(
        ["docker", "compose", "-f", str(COMPOSE_FILE), *args],
        check=True,
        timeout=120,
        capture_output=True,
    )
