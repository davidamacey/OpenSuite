"""A fake ring detector: the GET routes the adapter reads, answering from the fixtures.

Routes and paging follow OpenRingDetector's ``ring_detector/api`` (``events.py``, ``house.py``,
``settings.py``): pages answer ``items`` and ``next``. The cursor here is an offset; the real one
is the last row's uuid.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Response

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "producers" / "ring"
PICTURE = b"\xff\xd8\xff\xe0fake-poster"
SNAPSHOT = b"\xff\xd8\xff\xe0fake-snapshot"


def load(name: str) -> Any:
    """The body of one fixture."""
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))["body"]


def _page(items: list[Any], cursor: str | None, limit: int, cap: int | None) -> dict[str, Any]:
    start = int(cursor) if cursor else 0
    end = start + min(limit, cap or limit)
    return {"items": items[start:end], "next": str(end) if end < len(items) else None}


Limit = Annotated[int, Query(ge=1, le=100)]


def _row(rows: dict[str, Any], uuid: str) -> Any:
    if uuid not in rows:
        raise HTTPException(404, "not found")
    return rows[uuid]


def build_app(*, page_size: int | None = None, token: str | None = None) -> FastAPI:
    """``page_size`` caps every page; ``token`` makes each route ask for that bearer token."""

    def check(authorization: Annotated[str | None, Header()] = None) -> None:
        if token is not None and authorization != f"Bearer {token}":
            raise HTTPException(401, "Sign in first")

    events, visits = load("events"), load("visits")
    details, visit_details = load("event_details"), load("visit_details")
    subjects, system, overview = load("subjects"), load("system"), load("overview")
    snapshots = {row["uuid"] for row in overview["cameras"] if row["snapshot_at"]}
    posters = {row["uuid"] for row in events if row["has_poster"]}
    app = FastAPI(dependencies=[Depends(check)])

    @app.get("/api/events")
    def list_events(cursor: str | None = None, limit: Limit = 30) -> dict[str, Any]:
        return _page(events, cursor, limit, page_size)

    @app.get("/api/events/{uuid}")
    def get_event(uuid: str) -> Any:
        return _row(details, uuid)

    @app.get("/api/events/{uuid}/poster")
    def poster(uuid: str, w: Annotated[int | None, Query(ge=80, le=1280)] = None) -> Response:
        if uuid not in posters:
            raise HTTPException(404, "The picture is no longer stored")
        return Response(PICTURE, media_type="image/jpeg")

    @app.get("/api/visits")
    def list_visits(cursor: str | None = None, limit: Limit = 30) -> dict[str, Any]:
        return _page(visits, cursor, limit, page_size)

    @app.get("/api/visits/{uuid}")
    def get_visit(uuid: str) -> Any:
        return _row(visit_details, uuid)

    @app.get("/api/subjects")
    def list_subjects() -> Any:
        return subjects

    @app.get("/api/overview")
    def get_overview() -> Any:
        return overview

    @app.get("/api/cameras/{uuid}/snapshot")
    def snapshot(uuid: str) -> Response:
        if uuid not in snapshots:
            raise HTTPException(404, "No picture was taken yet")
        return Response(SNAPSHOT, media_type="image/jpeg")

    @app.get("/api/system")
    def get_system() -> Any:
        return system

    return app
