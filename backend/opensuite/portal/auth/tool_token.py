"""The Open WebUI tool's token: only its SHA-256 is configured."""

from __future__ import annotations

import hashlib
import hmac

from ..settings import PortalSettings


class HashedToolToken:
    """:class:`ToolTokenVerifier`. With no hash configured, no token is accepted."""

    def __init__(self, settings: PortalSettings) -> None:
        self._settings = settings

    def verify(self, token: str) -> bool:
        """Constant-time comparison of the token's hash."""
        expected = self._settings.tool_token_sha256
        if expected is None:
            return False
        given = hashlib.sha256(token.encode()).hexdigest()
        return hmac.compare_digest(
            given.encode(), expected.get_secret_value().strip().lower().encode()
        )
