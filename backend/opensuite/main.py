"""The FastAPI application and its lifespan."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI

from . import __version__
from .portal.auth.gate import GateGuard
from .portal.auth.tool_token import HashedToolToken
from .portal.resources import portal_resources
from .portal.routes import router as portal_router
from .portal.settings import PortalSettings
from .prober import Prober
from .registry import load_registry
from .routes import router
from .settings import Settings


def _client(settings: Settings, *, verify: bool) -> httpx.AsyncClient:
    limits = httpx.Limits(
        max_connections=settings.probe_concurrency,
        max_keepalive_connections=settings.probe_concurrency,
    )
    return httpx.AsyncClient(
        timeout=httpx.Timeout(settings.probe_timeout_s),
        limits=limits,
        verify=verify,
        follow_redirects=False,
        # Probes stay on the home network: proxy settings of the host do not apply.
        trust_env=False,
    )


def _log_stopped(task: asyncio.Task[None]) -> None:
    if not task.cancelled() and task.exception() is not None:
        logging.getLogger(__name__).error("the probe loop stopped", exc_info=task.exception())


def create_app(
    settings: Settings | None = None, portal_settings: PortalSettings | None = None
) -> FastAPI:
    """Build the application. The registry is read at start and a bad one stops the start."""
    settings = settings or Settings()
    portal_settings = portal_settings or PortalSettings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        registry = load_registry(settings.config_dir)
        # Apps with a self-signed certificate (``tls_verify: false``) need their own client: the
        # check only asks whether something answers and sends nothing.
        async with (
            portal_resources(portal_settings) as portal,
            _client(settings, verify=True) as client,
            _client(settings, verify=False) as unverified,
        ):
            app.state.portal = portal
            prober = Prober(registry.apps, settings, client, unverified)
            task = asyncio.create_task(prober.run(), name="probe-loop")
            task.add_done_callback(_log_stopped)
            app.state.settings = settings
            app.state.registry = registry
            app.state.prober = prober
            app.state.probe_task = task
            try:
                yield
            finally:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    # httpx logs every probe at INFO.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    app = FastAPI(title="OpenSuite Home", version=__version__, lifespan=lifespan)
    app.include_router(router)
    app.include_router(portal_router)
    if portal_settings.gate_secret_file:
        app.add_middleware(
            GateGuard,
            web_token=portal_settings.secret("web_api_token"),
            tools=HashedToolToken(portal_settings),
        )
    return app
