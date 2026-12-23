"""Household sign-in. A session is a random token; Redis keeps only its keyed hash, with expiry."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import secrets
from datetime import UTC, datetime, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from redis.asyncio import Redis

from ..errors import PortalError
from ..settings import MissingSecretError, PortalSettings
from . import Session

log = logging.getLogger(__name__)

_PREFIX = "opensuite:session:"
_TOKEN_BYTES = 32
_MAX_TOKEN_CHARS = 128


def _not_ready() -> PortalError:
    return PortalError(503, "not_ready", "Signing in is not set up yet.")


class RedisSessions:
    """:class:`SessionStore`."""

    def __init__(
        self, redis: Redis, settings: PortalSettings, hasher: PasswordHasher | None = None
    ) -> None:
        self._redis = redis
        self._settings = settings
        self._hasher = hasher or PasswordHasher()

    def _secret(self, name: str) -> str:
        try:
            return self._settings.secret(name)
        except MissingSecretError as error:
            log.error("%s", error)
            raise _not_ready() from None

    def _key(self, token: str) -> str:
        secret = self._secret("session_secret").encode()
        return _PREFIX + hmac.new(secret, token.encode(), hashlib.sha256).hexdigest()

    async def login(self, passphrase: str) -> Session | None:
        """A session when the passphrase is right."""
        stored = self._secret("household_passphrase_argon2")
        try:
            # Argon2 is slow on purpose: off the event loop.
            await asyncio.to_thread(self._hasher.verify, stored, passphrase)
        except VerifyMismatchError:
            return None
        except (VerificationError, InvalidHashError) as error:
            log.error("household_passphrase_argon2 is unusable (%s)", type(error).__name__)
            raise _not_ready() from None
        token = secrets.token_urlsafe(_TOKEN_BYTES)
        max_age = self._settings.session_max_age_s
        await self._redis.set(self._key(token), b"1", ex=max_age)
        return Session(token, datetime.now(UTC) + timedelta(seconds=max_age))

    async def verify(self, token: str) -> bool:
        """Whether the token is a live session."""
        if not 0 < len(token) <= _MAX_TOKEN_CHARS:
            return False
        return bool(await self._redis.exists(self._key(token)))

    async def logout(self, token: str) -> None:
        """Forget the session."""
        await self._redis.delete(self._key(token))
