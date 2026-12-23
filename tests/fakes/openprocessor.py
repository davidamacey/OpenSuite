"""A fake OpenProcessor: the library GET routes the adapter reads, answering from the fixtures.

Like the real app it refuses a request without a person key, a library the key is not for, and any
query parameter a route does not declare (``src/schemas/curation/wire_base.LibraryWire``). The
cursor here is an offset.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, Response

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "producers" / "openprocessor"
# A 1x1 JPEG.
JPEG = base64.b64decode(
    "/9j/4AAQSkZJRgABAQEASABIAAD/2wBDAP//////////////////////////////////////////////////////"
    "////////////////////////////////wgALCAABAAEBAREA/8QAFBABAAAAAAAAAAAAAAAAAAAAAP/aAAgBAQABPxA="
)


def load(name: str) -> Any:
    """The body of one fixture."""
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))["body"]


def _page(
    key: str, items: list[Any], cursor: str | None, limit: int, cap: int | None
) -> dict[str, Any]:
    start = int(cursor) if cursor else 0
    end = start + min(limit, cap or limit)
    return {
        "next_cursor": str(end) if end < len(items) else None,
        "total": len(items),
        "total_capped": False,
        "total_unknown": False,
        key: items[start:end],
    }


def _only(*names: str) -> Any:
    def check(request: Request) -> None:
        unknown = sorted(set(request.query_params) - set(names))
        if unknown:
            raise HTTPException(422, f"unknown query parameter(s): {unknown}")

    return Depends(check)


def _one(rows: dict[str, Any], image_id: str) -> dict[str, Any]:
    if image_id not in rows:
        raise HTTPException(404, "not in this library")
    row: dict[str, Any] = rows[image_id]
    return row


Limit = Annotated[int, Query(ge=1, le=500)]


def build_app(
    *,
    slug: str = "family",
    key: str | None = None,
    page_size: int | None = None,
    faces_off: bool = False,
) -> FastAPI:
    """One library called ``slug``. ``key`` is the only key accepted (any ``op_`` key when None);
    ``page_size`` caps every page; ``faces_off`` answers the people list as a library with face
    recognition off does."""
    buckets, tiles, photos = load("buckets"), load("tiles"), load("photos")
    videos, video_people = load("videos"), load("video_people")
    people, search = load("people"), load("search")

    def authorise(request: Request) -> None:
        given = request.headers.get("Authorization", "")
        if given != f"Bearer {key}" if key else not given.startswith("Bearer op_"):
            raise HTTPException(401, "not_signed_in")
        if request.path_params["project"] != slug:
            raise HTTPException(404, "project_not_found")

    router = APIRouter(prefix="/curation/projects/{project}", dependencies=[Depends(authorise)])

    @router.get("/library/timeline/buckets", dependencies=[_only("granularity", "collapse_stacks")])
    def timeline_buckets() -> Any:
        return buckets

    @router.get(
        "/library/timeline/photos",
        dependencies=[_only("bucket", "order", "cursor", "limit", "collapse_stacks")],
    )
    def timeline_photos(
        bucket: str, cursor: str | None = None, limit: Limit = 200
    ) -> dict[str, Any]:
        page = _page("photos", tiles.get(bucket, []), cursor, limit, page_size)
        return page | {"bucket": bucket}

    @router.get("/library/photos/{image_id}", dependencies=[_only()])
    def photo_detail(image_id: str) -> dict[str, Any]:
        return _one(photos, image_id)

    @router.get("/library/videos/{image_id}", dependencies=[_only()])
    def video_detail(image_id: str) -> dict[str, Any]:
        return _one(videos, image_id)

    @router.get("/library/videos/{image_id}/people", dependencies=[_only()])
    def people_of_video(image_id: str) -> dict[str, Any]:
        return _one(video_people, image_id)

    @router.get("/library/people", dependencies=[_only("cursor", "limit", "named")])
    def list_people(
        cursor: str | None = None, limit: Limit = 200, named: bool | None = None
    ) -> dict[str, Any]:
        if faces_off:
            raise HTTPException(409, "faces_off")
        rows = [p for p in people if named is None or (p["name"] is not None) == named]
        return _page("people", rows, cursor, limit, page_size)

    @router.get("/library/search", dependencies=[_only("q", "cursor", "limit")])
    def library_search(q: str, limit: Limit = 200) -> dict[str, Any]:
        return {**search, "photos": search["photos"][:limit]}

    @router.get("/images/{image_id}/thumbnail", dependencies=[_only("size")])
    def thumbnail(image_id: str, size: Annotated[int, Query(ge=32, le=1600)] = 256) -> Response:
        _one(photos, image_id)
        return Response(JPEG, media_type="image/jpeg")

    app = FastAPI()
    app.include_router(router)
    return app
