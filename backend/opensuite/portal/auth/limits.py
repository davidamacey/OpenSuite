"""Limits on sign-in attempts, with the ``limits`` library's moving window."""

from __future__ import annotations

import math
import time
from typing import Any

from limits import RateLimitItemPerHour, RateLimitItemPerMinute
from limits.aio.storage import RedisStorage, Storage
from limits.aio.strategies import MovingWindowRateLimiter
from redis.asyncio import Redis

PER_CLIENT = RateLimitItemPerMinute(5)
OVERALL = RateLimitItemPerHour(30)
_MAX_CLIENT_CHARS = 64


def redis_storage(redis: Redis) -> Storage:
    """``limits`` on the portal's own Redis client, with its pool and timeouts."""
    options: dict[str, Any] = {"connection_pool": redis.connection_pool}
    return RedisStorage("async+redis://", implementation="redispy", **options)


class LoginLimits:
    """:class:`LoginLimiter`: 5 a minute for a client, 30 an hour for everyone."""

    def __init__(self, storage: Storage) -> None:
        self._limiter = MovingWindowRateLimiter(storage)

    async def hit(self, client: str) -> int | None:
        """Count one attempt; seconds to wait when it is refused."""
        # In this order, so that a refused client does not use up the household's attempts.
        for limit, who in ((PER_CLIENT, client[:_MAX_CLIENT_CHARS]), (OVERALL, "everyone")):
            if not await self._limiter.hit(limit, "sign-in", who):
                stats = await self._limiter.get_window_stats(limit, "sign-in", who)
                return max(1, math.ceil(stats.reset_time - time.time()))
        return None
