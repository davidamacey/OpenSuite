"""Wire models: what the API answers. The frontend's types are generated from these."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel

from .prober import Status
from .registry import Icon


class AppOut(BaseModel):
    """One card."""

    id: str
    name: str
    description: str
    icon: Icon
    status: Status
    status_label: str
    checked_at: datetime | None
    url: str | None


class GroupOut(BaseModel):
    """One heading with its cards."""

    id: str
    name: str
    apps: list[AppOut]


class AppsOut(BaseModel):
    """The whole page."""

    title: str
    refresh_seconds: float
    groups: list[GroupOut]


class HealthOut(BaseModel):
    """Liveness and readiness."""

    status: str


class ErrorOut(BaseModel):
    """A refused request."""

    detail: str
