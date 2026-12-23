"""Errors a service raises and the API answers, without any web framework import."""

from __future__ import annotations

from typing import Literal

ErrorCode = Literal[
    "bad_filter",
    "bad_request",
    "busy",
    "cursor_invalid",
    "index_unavailable",
    "llm_refused",
    "llm_unavailable",
    "not_found",
    "not_ready",
    "rate_limited",
    "signin_failed",
    "signin_required",
]


class PortalError(Exception):
    """A refused request: an HTTP status, a stable code and a sentence for a person."""

    def __init__(
        self, status: int, code: ErrorCode, message: str, *, retry_after: int | None = None
    ) -> None:
        super().__init__(status, code, message)
        self.status = status
        self.code = code
        self.message = message
        self.retry_after = retry_after


def not_ready() -> PortalError:
    """The part behind this route is not wired yet."""
    return PortalError(503, "not_ready", "This part of the portal is not ready.", retry_after=60)
