"""Household sign-in and the tool's token.

``sessions`` implements :class:`SessionStore`, ``tool_token`` implements
:class:`ToolTokenVerifier`, ``limits`` implements :class:`LoginLimiter`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol


@dataclass(frozen=True)
class Session:
    """A new session."""

    token: str = field(repr=False)
    expires_at: datetime


class SessionStore(Protocol):
    """Sessions, stored as hashes of their tokens."""

    async def login(self, passphrase: str) -> Session | None:
        """A session when the passphrase is right."""
        ...

    async def verify(self, token: str) -> bool:
        """Whether the token is a live session."""
        ...

    async def logout(self, token: str) -> None:
        """Forget the session."""
        ...


class ToolTokenVerifier(Protocol):
    """The Open WebUI tool's token."""

    def verify(self, token: str) -> bool:
        """Constant-time comparison of the token's hash."""
        ...


class LoginLimiter(Protocol):
    """Sign-in attempts per client and overall."""

    async def hit(self, client: str) -> int | None:
        """Count one attempt; seconds to wait when it is refused."""
        ...
