"""The page cursor: a signed keyset position that belongs to one search."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from dataclasses import dataclass

from ..errors import PortalError
from ..schemas import SearchFilters

_VERSION = 1


@dataclass(frozen=True)
class Position:
    """The last moment of a page, as the order sees it."""

    score: float
    captured: float | None
    key: str


def query_hash(q: str, filters: SearchFilters) -> str:
    """The same for the same search, however its chips are ordered."""
    narrowed = SearchFilters.model_dump(
        filters, mode="json", include=set(SearchFilters.model_fields)
    )
    narrowed["kind"] = sorted(set(filters.kind))
    canonical = json.dumps([q, narrowed], sort_keys=True)
    return hashlib.sha256(canonical.encode()).hexdigest()[:32]


def _encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _signature(secret: str, body: str) -> str:
    return _encode(hmac.new(secret.encode(), body.encode(), hashlib.sha256).digest())


def encode(secret: str, digest: str, position: Position) -> str:
    """``base64(payload).base64(HMAC-SHA256)``."""
    payload = {
        "v": _VERSION,
        "q": digest,
        "s": position.score,
        "t": position.captured,
        "k": position.key,
    }
    body = _encode(json.dumps(payload, separators=(",", ":")).encode())
    return f"{body}.{_signature(secret, body)}"


def decode(secret: str, digest: str, cursor: str) -> Position:
    """The position of a cursor this server signed for this search.

    Raises:
        PortalError: 400 ``cursor_invalid`` for anything else.
    """
    refused = PortalError(400, "cursor_invalid", "Start the search again.")
    body, _, signature = cursor.partition(".")
    if not cursor.isascii() or not hmac.compare_digest(signature, _signature(secret, body)):
        raise refused
    # Signed by this server, so the shape is known; only the version and the search may differ.
    payload = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    if payload["v"] != _VERSION or payload["q"] != digest:
        raise refused
    return Position(payload["s"], payload["t"], payload["k"])
