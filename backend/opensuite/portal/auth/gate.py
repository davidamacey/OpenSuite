"""Behind a sign-in gate, the API answers only the web server and the Hearth tool.

The gate signs people in before they reach the web page. Whatever else is on the API's networks has
passed no sign-in, so every request but the health check has to show a token.
"""

from __future__ import annotations

import hmac

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from ..schemas import ErrorEnvelope
from . import ToolTokenVerifier

_FROM_WEB_HEADER = "x-web-token"
_OPEN_PATH = "/healthz"  # the container's health check


def from_web(headers: Headers, web_token: str) -> bool:
    """Whether the web server sent the request. Compared in constant time."""
    sent = headers.get(_FROM_WEB_HEADER, "")
    return hmac.compare_digest(sent.encode("latin-1"), web_token.encode("utf-8"))


class GateGuard:
    """Refuses, before any route, a request with neither the web token nor the tool token."""

    def __init__(self, app: ASGIApp, *, web_token: str, tools: ToolTokenVerifier) -> None:
        self._app = app
        self._web_token = web_token
        self._tools = tools

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Pass the request on, or answer that sign-in is required."""
        if scope["type"] == "http" and scope["path"] != _OPEN_PATH and not self._known(scope):
            body = ErrorEnvelope(code="signin_required", message="Please sign in.")
            await JSONResponse(body.model_dump(), 401)(scope, receive, send)
            return
        await self._app(scope, receive, send)

    def _known(self, scope: Scope) -> bool:
        headers = Headers(scope=scope)
        if from_web(headers, self._web_token):
            return True
        scheme, _, token = headers.get("authorization", "").partition(" ")
        return scheme.lower() == "bearer" and bool(token) and self._tools.verify(token)
