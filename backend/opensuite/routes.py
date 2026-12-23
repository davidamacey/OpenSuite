"""HTTP routes: thin adapters over the service."""

from __future__ import annotations

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status

from .links import visitor_hostname
from .prober import Prober
from .registry import Registry
from .schemas import AppsOut, ErrorOut, HealthOut
from .service import list_apps
from .settings import Settings

router = APIRouter()


def _settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def _registry(request: Request) -> Registry:
    registry: Registry = request.app.state.registry
    return registry


def _prober(request: Request) -> Prober:
    prober: Prober = request.app.state.prober
    return prober


def _hostname(
    host: Annotated[str, Header()] = "",
    x_forwarded_host: Annotated[str | None, Header()] = None,
) -> str:
    """The host the visitor typed: the web container forwards it as ``X-Forwarded-Host``."""
    name = visitor_hostname(x_forwarded_host or host)
    if name is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "unusable Host header")
    return name


@router.get("/v1/apps", responses={400: {"model": ErrorOut}})
async def get_apps(
    registry: Annotated[Registry, Depends(_registry)],
    prober: Annotated[Prober, Depends(_prober)],
    settings: Annotated[Settings, Depends(_settings)],
    hostname: Annotated[str, Depends(_hostname)],
) -> AppsOut:
    """The apps, their last status and a link for this visitor."""
    return list_apps(registry, prober, hostname, settings.probe_interval_s)


@router.get("/healthz")
async def healthz() -> HealthOut:
    """The process answers."""
    return HealthOut(status="ok")


@router.get("/readyz", responses={503: {"model": ErrorOut}})
async def readyz(request: Request, prober: Annotated[Prober, Depends(_prober)]) -> HealthOut:
    """Every app has been checked once and the checking loop is still running."""
    task: asyncio.Task[None] = request.app.state.probe_task
    if task.done() or not prober.first_round_done:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "not checking yet")
    return HealthOut(status="ready")
