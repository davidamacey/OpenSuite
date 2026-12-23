"""What one API process holds for the portal: the pool and the Redis client."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from .db.session import create_engine, session_factory
from .settings import PortalSettings

REDIS_TIMEOUT_S = 2.0


@dataclass
class PortalResources:
    """Shared clients. Whoever builds something that must be closed adds it to ``closers``."""

    settings: PortalSettings
    engine: AsyncEngine
    sessions: async_sessionmaker[AsyncSession]
    redis: Redis
    closers: list[Callable[[], Awaitable[None]]] = field(default_factory=list)


def redis_url(settings: PortalSettings) -> str:
    """``redis_url`` with the database of sessions, limits and query vectors."""
    url = settings.redis_url
    netloc = str(url).split("://", 1)[1].split("/", 1)[0]
    return f"{url.scheme}://{netloc}/{settings.session_redis_db}"


@asynccontextmanager
async def portal_resources(settings: PortalSettings) -> AsyncIterator[PortalResources]:
    """Build the clients and close them at the end. Nothing connects until first use."""
    logging.getLogger("opensuite").setLevel(settings.log_level)
    engine = create_engine(settings)
    redis = Redis.from_url(
        redis_url(settings),
        socket_connect_timeout=REDIS_TIMEOUT_S,
        socket_timeout=REDIS_TIMEOUT_S,
    )
    resources = PortalResources(settings, engine, session_factory(engine), redis)
    try:
        yield resources
    finally:
        for close in reversed(resources.closers):
            await close()
        await redis.aclose()
        await engine.dispose()
