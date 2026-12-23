"""OpenProcessor libraries, read through ``/curation/projects/{project}/library`` GET routes
(``src/routers/curation/library_*.py``).

One adapter per library, each with the key a person created for it (``library.read`` and
``curation.read``, the latter for thumbnails). A library without a key is not read, and there is
no other credential to fall back to: a service key has no ``library.read`` and is refused.

The bytes of a picture need the key, so a browser gets thumbnails through the portal and nothing
plays directly from the app.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Iterable, Mapping
from datetime import UTC, datetime
from typing import Literal, get_args
from urllib.parse import quote

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

from ..settings import OpLibrary, PortalSettings
from .base import ProducerShapeError
from .http import Bounds, ProducerHttp
from .models import (
    THUMBNAIL_MAX_BYTES,
    AppPath,
    AssetDoc,
    AssetLink,
    AssetRef,
    GroupRef,
    ItemDoc,
    LiveHit,
    MediaLink,
    PersonDoc,
    ProducerKey,
    Thumbnail,
    TrackDoc,
    TrackKind,
)
from .openaudio import CursorPage, cursor_pages, seconds

log = logging.getLogger(__name__)

PROJECT = "/curation/projects/{project}"
LIBRARY = f"{PROJECT}/library"
PAGE_SIZE = 200  # the app's default; it allows 500
THUMBNAIL_SIDE = 720  # a stored rendition (``src/domain/derived_keys.RENDITIONS``)
# The timeline shows a stack of near-copies once unless told otherwise; the index wants them all.
_EVERY_PHOTO = {"collapse_stacks": False}
_ImageType = Literal["image/jpeg", "image/png", "image/webp"]
_MediaKind = Literal["photo", "video"]


class _Wire(BaseModel):
    model_config = ConfigDict(extra="ignore", hide_input_in_errors=True)


class _Bucket(_Wire):
    key: str
    count: int


class _Buckets(_Wire):
    buckets: list[_Bucket]


class _Tile(_Wire):
    image_id: str
    media_kind: _MediaKind
    taken_local: str | None
    duration_s: float | None


class _TilePage(CursorPage):
    photos: list[_Tile]


class _Capture(_Wire):
    taken_local: datetime | None = None
    taken_utc: datetime | None = None


class _Text(_Wire):
    ocr: str


class _Object(_Wire):
    display_name: str


class _Face(_Wire):
    person_id: str | None
    name: str | None


class _Photo(_Wire):
    image_id: str
    file_name: str
    media_kind: _MediaKind
    capture: _Capture
    title: str | None
    caption: str | None
    keywords: list[str]
    objects: list[_Object]
    text: _Text
    faces: list[_Face]


class _Span(_Wire):
    start_s: float
    end_s: float


class _VideoObject(_Wire):
    class_name: str
    spans: list[_Span]


class _Video(_Wire):
    duration_s: float | None
    objects: list[_VideoObject]


class _VideoPerson(_Wire):
    person_id: str
    name: str | None
    spans: list[_Span]


class _VideoPeople(_Wire):
    people: list[_VideoPerson]


class _Person(_Wire):
    person_id: str
    name: str | None


class _PeoplePage(CursorPage):
    people: list[_Person]


class _Moment(_Wire):
    start_s: float
    end_s: float


class _Hit(_Wire):
    image_id: str
    score: float
    moment: _Moment | None


class _Search(_Wire):
    photos: list[_Hit]


def _track(kind: TrackKind, items: Iterable[ItemDoc]) -> list[TrackDoc]:
    found = tuple(items)
    return [TrackDoc(kind=kind, items=found)] if found else []


def _text_tracks(photo: _Photo) -> list[TrackDoc]:
    """What photos and videos share: the caption, the keywords and the text in the picture."""
    caption, ocr = (photo.caption or "").strip(), photo.text.ocr.strip()
    return [
        *_track("caption", [ItemDoc(text=caption)] if caption else []),
        *_track("label", (ItemDoc(label=word) for word in photo.keywords if word)),
        *_track("ocr", [ItemDoc(text=ocr)] if ocr else []),
    ]


def _photo_tracks(photo: _Photo) -> list[TrackDoc]:
    # A person is in a photo once however many of their faces were found; unnamed faces have
    # nothing to search for.
    named = {face.person_id: face.name for face in photo.faces if face.person_id and face.name}
    return [
        *_track("object", (ItemDoc(label=found.display_name) for found in photo.objects)),
        *_track(
            "face",
            (ItemDoc(label=name, person_external_id=person) for person, name in named.items()),
        ),
    ]


def _video_tracks(video: _Video, people: _VideoPeople) -> list[TrackDoc]:
    return [
        *_track(
            "object",
            (
                ItemDoc(
                    label=found.class_name.replace("_", " "),
                    start_s=span.start_s,
                    end_s=span.end_s,
                )
                for found in video.objects
                for span in found.spans
            ),
        ),
        *_track(
            "face",
            (
                ItemDoc(
                    label=person.name,
                    person_external_id=person.person_id,
                    start_s=span.start_s,
                    end_s=span.end_s,
                )
                for person in people.people
                if person.name
                for span in person.spans
            ),
        ),
    ]


def _taken(capture: _Capture) -> datetime | None:
    """The instant, or the camera's wall clock read as UTC when the photo has no known offset."""
    moment = capture.taken_utc or capture.taken_local
    if moment is None or moment.tzinfo is not None:
        return moment
    return moment.replace(tzinfo=UTC)


class OpenProcessorAdapter:
    """The reader of one library."""

    key: ProducerKey = "openprocessor"

    def __init__(
        self,
        settings: PortalSettings,
        library: OpLibrary,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if library.key is None:
            raise ValueError(f"library {library.slug} has no key")
        self.account = library.slug
        self._project = {"project": library.slug}
        self._http = ProducerHttp(
            str(settings.op_url),
            Bounds(settings.op_timeout_s, settings.op_max_rps, settings.max_response_bytes),
            headers={"Authorization": f"Bearer {library.key.get_secret_value()}"},
            transport=transport,
        )

    async def enumerate(
        self, known_groups: Mapping[str, int]
    ) -> AsyncIterator[AssetRef | GroupRef]:
        """Every photo and video, by timeline month; a month with the known count is skipped."""
        buckets = await self._http.get(
            f"{LIBRARY}/timeline/buckets",
            _Buckets,
            path=self._project,
            params={"granularity": "month", **_EVERY_PHOTO},
        )
        for bucket in buckets.buckets:
            skipped = known_groups.get(bucket.key) == bucket.count
            yield GroupRef(name=bucket.key, count=bucket.count, skipped=skipped)
            if skipped:
                continue
            async for ref in self._bucket(bucket.key):
                yield ref

    async def _bucket(self, bucket: str) -> AsyncIterator[AssetRef]:
        pages = cursor_pages(
            self._http,
            f"{LIBRARY}/timeline/photos",
            _TilePage,
            path=self._project,
            params={"bucket": bucket, "order": "added", "limit": PAGE_SIZE, **_EVERY_PHOTO},
        )
        async for page in pages:
            for tile in page.photos:
                duration = "" if tile.duration_s is None else tile.duration_s
                yield AssetRef(
                    external_id=tile.image_id,
                    kind=tile.media_kind,
                    fingerprint=f"{tile.media_kind}|{tile.taken_local or ''}|{duration}",
                    group=bucket,
                )

    async def fetch(self, ref: AssetRef) -> AssetDoc:
        """A photo's caption, keywords, text, objects and people; a video's with their times."""
        path = {**self._project, "image_id": ref.external_id}
        photo = await self._http.get(f"{LIBRARY}/photos/{{image_id}}", _Photo, path=path)
        video = people = None
        if photo.media_kind == "video":
            video = await self._http.get(f"{LIBRARY}/videos/{{image_id}}", _Video, path=path)
            people = await self._http.get(
                f"{LIBRARY}/videos/{{image_id}}/people", _VideoPeople, path=path
            )
        try:
            found = (
                _video_tracks(video, people)
                if video is not None and people is not None
                else _photo_tracks(photo)
            )
            return AssetDoc(
                external_id=photo.image_id,
                kind=photo.media_kind,
                title=photo.title or photo.file_name,
                duration_s=video.duration_s if video else None,
                captured_at=_taken(photo.capture),
                link={"slug": self.account},
                tracks=(*_text_tracks(photo), *found),
            )
        except ValidationError as exc:
            # ``from None``: keep names and captions out of the traceback.
            raise ProducerShapeError(f"photo: {exc.error_count()} bad field(s)") from None

    async def people(self) -> AsyncIterator[PersonDoc]:
        """The named people; none while the library has face recognition off."""
        pages = cursor_pages(
            self._http,
            f"{LIBRARY}/people",
            _PeoplePage,
            path=self._project,
            params={"named": True, "limit": PAGE_SIZE},
        )
        try:
            async for page in pages:
                for person in page.people:
                    if person.name:
                        yield PersonDoc(external_id=person.person_id, name=person.name[:200])
        except ProducerShapeError as exc:
            # 409 ``faces_off``; the client reports the status and nothing of the body.
            if str(exc) != "status 409":
                raise

    async def live_search(self, q: str, limit: int) -> list[LiveHit] | None:
        """The library's own search by words and meaning, in its order."""
        found = await self._http.get(
            f"{LIBRARY}/search",
            _Search,
            path=self._project,
            params={"q": q, "limit": min(limit, PAGE_SIZE)},
        )
        try:
            return [
                LiveHit(
                    external_id=hit.image_id,
                    start_s=hit.moment.start_s if hit.moment else None,
                    end_s=hit.moment.end_s if hit.moment else None,
                    score=hit.score,
                )
                for hit in found.photos
            ]
        except ValidationError as exc:
            raise ProducerShapeError(f"search: {exc.error_count()} bad field(s)") from None

    async def thumbnail(self, external_id: str) -> Thumbnail:
        """The mid-size picture of a photo, or a video's poster."""
        content, media_type = await self._http.get_bytes(
            f"{PROJECT}/images/{{image_id}}/thumbnail",
            path={**self._project, "image_id": external_id},
            params={"size": THUMBNAIL_SIDE},
            max_bytes=THUMBNAIL_MAX_BYTES,
        )
        # An empty 200 comes from the API behind the front, which names the file and sends no bytes.
        for allowed in get_args(_ImageType):
            if content and media_type == allowed:
                return Thumbnail(content=content, content_type=allowed)
        raise ProducerShapeError("thumbnail is not an image the portal shows")

    async def media(self, asset: AssetLink, t: float | None) -> MediaLink | None:
        """None: the app gives a picture or a video only to a request that carries a credential."""
        return None

    def open_link(self, asset: AssetLink, t: float | None) -> AppPath:
        """The viewer page in Cropwright; ``t`` seeks a video."""
        slug = asset.link.get("slug") or self.account
        path = f"/p/{quote(slug, safe='')}/library/photo/{quote(asset.external_id, safe='')}"
        if t is not None and asset.kind == "video":
            path += f"?t={seconds(max(t, 0.0))}"
        return AppPath(app_id=self.key, path=path)

    async def aclose(self) -> None:
        """Close the HTTP client."""
        await self._http.aclose()


def create_adapters(settings: PortalSettings) -> list[OpenProcessorAdapter]:
    """One adapter per library that a person gave a key for."""
    adapters = []
    for library in settings.op_libraries:
        if library.key is None:
            log.warning(
                "openprocessor library %s is not read: secret %s is not set",
                library.slug,
                library.secret_name,
            )
            continue
        adapters.append(OpenProcessorAdapter(settings, library))
    return adapters
