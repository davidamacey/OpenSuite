"""A fake OpenAudio: the GET routes the adapter reads, answering from the fixtures.

Routes and paging follow OpenAudio's ``backend/app/api/routes`` and ``schemas/common.Page``.
The cursor here is an offset; the real one is opaque to the reader too.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Any

from fastapi import FastAPI, Header, HTTPException, Query

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "producers" / "openaudio"


def load(name: str) -> Any:
    """The body of one fixture."""
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))["body"]


def _page(items: list[Any], cursor: str | None, limit: int, cap: int | None) -> dict[str, Any]:
    start = int(cursor) if cursor else 0
    end = start + min(limit, cap or limit)
    return {"items": items[start:end], "next_cursor": str(end) if end < len(items) else None}


Limit = Annotated[int, Query(ge=1, le=200)]


def build_app(*, page_size: int | None = None, token: str | None = None) -> FastAPI:
    """``page_size`` caps every page; ``token`` makes each route ask for that bearer token."""
    recordings = {row["id"]: row for row in load("recordings")}
    annotations, speakers = load("annotations"), load("speakers")
    identities, search = load("identities"), load("search")
    app = FastAPI()

    def check(authorization: str | None) -> None:
        if token is not None and authorization != f"Bearer {token}":
            raise HTTPException(401, "a valid bearer token is required")

    def found(recording_id: str) -> dict[str, Any]:
        if recording_id not in recordings:
            raise HTTPException(404, "recording not found")
        row: dict[str, Any] = recordings[recording_id]
        return row

    @app.get("/api/v1/recordings")
    def list_recordings(
        cursor: str | None = None,
        limit: Limit = 50,
        authorization: Annotated[str | None, Header()] = None,
    ) -> dict[str, Any]:
        check(authorization)
        return _page(list(recordings.values()), cursor, limit, page_size)

    @app.get("/api/v1/recordings/{recording_id}")
    def get_recording(
        recording_id: str, authorization: Annotated[str | None, Header()] = None
    ) -> dict[str, Any]:
        check(authorization)
        return found(recording_id)

    @app.get("/api/v1/recordings/{recording_id}/annotations")
    def list_annotations(
        recording_id: str,
        cursor: str | None = None,
        limit: Limit = 200,
        authorization: Annotated[str | None, Header()] = None,
    ) -> dict[str, Any]:
        check(authorization)
        found(recording_id)
        return _page(annotations.get(recording_id, []), cursor, limit, page_size)

    @app.get("/api/v1/recordings/{recording_id}/speakers")
    def list_speakers(
        recording_id: str, authorization: Annotated[str | None, Header()] = None
    ) -> list[Any]:
        check(authorization)
        found(recording_id)
        rows: list[Any] = speakers.get(recording_id, [])
        return rows

    @app.get("/api/v1/identities")
    def list_identities(
        cursor: str | None = None,
        limit: Limit = 50,
        authorization: Annotated[str | None, Header()] = None,
    ) -> dict[str, Any]:
        check(authorization)
        return _page(identities, cursor, limit, page_size)

    @app.get("/api/v1/search")
    def search_audio(
        q: Annotated[str, Query(min_length=1, max_length=500)],
        limit: Annotated[int, Query(ge=1, le=50)] = 20,
        authorization: Annotated[str | None, Header()] = None,
    ) -> dict[str, Any]:
        check(authorization)
        return {"items": search["items"][:limit]}

    return app
