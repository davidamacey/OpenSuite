"""One process per fake: ``FAKE_APP`` picks which one, for the e2e compose overlay.

Every fake is a module ``tests.fakes.<name>`` with ``build_app()`` that returns an ASGI app.
"""

from __future__ import annotations

import importlib
import os

from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send

FAKES = ("opentranscribe", "openaudio", "openprocessor", "llm")
HEALTH_PATH = "/_fake/health"


def _with_health(inner: ASGIApp) -> ASGIApp:
    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["path"] == HEALTH_PATH:
            await PlainTextResponse("ok")(scope, receive, send)
            return
        await inner(scope, receive, send)

    return app


def build_app() -> ASGIApp:
    """The fake that ``FAKE_APP`` names, with a health route of its own."""
    name = os.environ.get("FAKE_APP", "")
    if name not in FAKES:
        raise ValueError(f"FAKE_APP must be one of {', '.join(FAKES)}")
    inner: ASGIApp = importlib.import_module(f"tests.fakes.{name}").build_app()
    return _with_health(inner)
