"""A fake OpenTranscribe: the routes the adapter reads, served from the committed fixtures.

Response shapes and paging follow transcribe-app ``release/v0.7.0`` (faa65767ef), routes
``backend/app/api/endpoints/{auth/login,files/listing,files/single_file,files/segments,
summaries/summary_access,speakers/speaker_profiles,files/media_delivery}.py``.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import parse_qs

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Request, Response

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "producers" / "opentranscribe"
THUMBNAIL = b"\xff\xd8\xff\xe0fake-jpeg\xff\xd9"


def _load(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    return data


def _page(
    request: Request, rows: list[Any], cursor: str | None, limit: int
) -> tuple[list[Any], str | None]:
    start = int(cursor or 0)
    end = start + min(limit, request.app.state.page_size or limit)
    return rows[start:end], str(end) if end < len(rows) else None


def _file(request: Request, file_uuid: str) -> dict[str, Any]:
    for row in request.app.state.files:
        if row["uuid"] == file_uuid:
            found: dict[str, Any] = row
            return found
    raise HTTPException(404, "File not found")


def _signed_in(request: Request, authorization: Annotated[str, Header()] = "") -> None:
    if authorization.removeprefix("Bearer ") not in request.app.state.tokens:
        raise HTTPException(401, "Could not validate credentials")


File = Annotated[dict[str, Any], Depends(_file)]
reads = APIRouter(dependencies=[Depends(_signed_in)])
sign_in = APIRouter()


@sign_in.post("/api/auth/login")
async def login(request: Request) -> dict[str, Any]:
    state = request.app.state
    form = parse_qs((await request.body()).decode())
    given = form.get("password", [""])[0]
    wrong = state.password is not None and given != state.password
    if not form.get("username") or not given or wrong:
        raise HTTPException(401, "Incorrect username or password")
    state.sign_ins += 1
    token = f"fake-access-{state.sign_ins}"
    state.tokens.add(token)
    return {
        "access_token": token,
        "token_type": "bearer",
        "refresh_token": "fake-refresh",
        "expires_in": state.token_lifetime_s,
    }


@reads.get("/api/files")
async def list_files(
    request: Request, cursor: str | None = None, limit: int = 20
) -> dict[str, Any]:
    files = request.app.state.files
    items, following = _page(request, files, cursor, limit)
    return {
        "items": items,
        "total": len(files) if cursor is None else None,
        "limit": limit,
        "next_cursor": following,
        "has_more": following is not None,
    }


@reads.get("/api/files/{file_uuid}")
async def detail(file: File) -> dict[str, Any]:
    return file


@reads.get("/api/files/{file_uuid}/segments")
async def segments(
    request: Request, file: File, segment_cursor: str | None = None, segment_limit: int = 500
) -> dict[str, Any]:
    pending = file["uuid"] in request.app.state.redaction_pending
    rows = [] if pending else request.app.state.segments.get(file["uuid"], [])
    items, following = _page(request, rows, segment_cursor, segment_limit)
    return {
        "transcript_segments": items,
        "grouped_segments": [],
        "total_segments": len(rows),
        "next_segment_cursor": following,
        "redaction_pending": pending,
        "redaction_status": "pending" if pending else None,
    }


@reads.get("/api/files/{file_uuid}/summary")
async def summary(request: Request, file: File) -> dict[str, Any]:
    if file["uuid"] not in request.app.state.summaries:
        raise HTTPException(404, "No summary available for this file.")
    found: dict[str, Any] = request.app.state.summaries[file["uuid"]]
    return found


@reads.get("/api/files/{file_uuid}/thumbnail")
async def thumbnail(file: File) -> Response:
    if file["thumbnail_url"] is None:
        raise HTTPException(404, "Thumbnail not found")
    return Response(THUMBNAIL, media_type="image/jpeg")


@reads.get("/api/speaker-profiles/profiles")
async def profiles(request: Request, cursor: str | None = None, limit: int = 50) -> dict[str, Any]:
    items, following = _page(request, request.app.state.profiles, cursor, limit)
    return {"items": items, "next_cursor": following}


def build_app(
    *, password: str | None = None, page_size: int | None = None, token_lifetime_s: int = 3600
) -> FastAPI:
    """The fake as an ASGI app.

    Any non-empty sign-in is accepted unless ``password`` names the only right one.
    ``page_size`` caps every page, so that paging can be seen with a few rows.
    Tests change ``app.state.{files,segments,summaries,profiles,tokens}`` and read
    ``app.state.requests``.
    """
    app = FastAPI()
    transcripts = _load("segments.json")
    app.state.files = _load("files.json")["body"]
    app.state.segments = transcripts["body"]
    app.state.redaction_pending = set(transcripts["redaction_pending"])
    app.state.summaries = _load("summaries.json")["body"]
    app.state.profiles = _load("profiles.json")["body"]
    app.state.password = password
    app.state.page_size = page_size
    app.state.token_lifetime_s = token_lifetime_s
    app.state.tokens = set()
    app.state.sign_ins = 0
    app.state.requests = []

    @app.middleware("http")
    async def record(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        app.state.requests.append((request.method, request.url.path, dict(request.query_params)))
        return await call_next(request)

    app.include_router(sign_in)
    app.include_router(reads)
    return app
