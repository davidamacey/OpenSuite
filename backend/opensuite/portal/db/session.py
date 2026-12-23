"""The bounded connection pool and its sessions.

The pool never overflows: a request that waits longer than ``db_pool_timeout_s`` gets
``sqlalchemy.exc.TimeoutError``, which the API answers as 503. An engine belongs to one event
loop, so a task that runs its own loop builds one and disposes of it.
"""

from __future__ import annotations

from sqlalchemy import URL
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from ..settings import PortalSettings

CONNECT_TIMEOUT_S = 3


def database_url(settings: PortalSettings) -> URL:
    """The psycopg 3 URL of the index; printing it hides the password."""
    password = settings.db_password
    return URL.create(
        "postgresql+psycopg",
        username=settings.db_user,
        password=password.get_secret_value() if password else None,
        host=settings.db_host,
        port=settings.db_port,
        database=settings.db_name,
    )


def create_engine(
    settings: PortalSettings, *, statement_timeout_ms: int | None = None
) -> AsyncEngine:
    """A pooled engine; it connects on first use.

    ``statement_timeout_ms`` replaces the request path's limit, for work that may run longer.
    """
    timeout_ms = statement_timeout_ms or settings.db_statement_timeout_ms
    return create_async_engine(
        database_url(settings),
        pool_size=settings.db_pool_size,
        max_overflow=0,
        pool_timeout=settings.db_pool_timeout_s,
        pool_pre_ping=True,
        hide_parameters=True,
        connect_args={
            "connect_timeout": CONNECT_TIMEOUT_S,
            "options": f"-c statement_timeout={timeout_ms}",
        },
    )


def session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Sessions whose objects stay readable after a commit."""
    return async_sessionmaker(engine, expire_on_commit=False)
