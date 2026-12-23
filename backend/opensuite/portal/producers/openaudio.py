"""OpenAudio, read through its current ``/api/v1`` GET routes (``backend/app/api/routes``).

OpenAudio has no accounts today, so there is one adapter and it sends no credential. When the app
gains a read token, the secret ``oa_token`` (``OPENSUITE_OA_TOKEN_FILE``) is sent as a bearer
token. OpenAudio has no thumbnails. Speech, speaker, overlap, language and synthetic-voice marks
hold nothing to search for and are left out.
"""

from __future__ import annotations

import math
from collections.abc import AsyncIterator, Iterable, Mapping
from typing import Literal
from urllib.parse import quote
from uuid import UUID

import httpx
from pydantic import AwareDatetime, BaseModel, ConfigDict, RootModel, ValidationError

from ..settings import PortalSettings, read_secret
from .base import ProducerNotFound, ProducerShapeError
from .http import Bounds, Params, ProducerHttp
from .models import (
    AppPath,
    AssetDoc,
    AssetLink,
    AssetRef,
    GroupRef,
    ItemDoc,
    LiveHit,
    MediaLink,
    Origin,
    PersonDoc,
    ProducerKey,
    Thumbnail,
    TrackDoc,
    TrackKind,
)

PAGE_SIZE = 200  # the most ``schemas/common.Page`` routes give
MAX_PAGES = 10_000
SEARCH_LIMIT = 50  # ``schemas/understanding.MAX_SEARCH_LIMIT``
EXCERPT_S = 60.0  # the app allows 120; a minute of WAV is enough to listen around a moment
# The layers that are indexed, and whether their label is the words themselves.
_LAYERS: Mapping[str, tuple[TrackKind, bool]] = {
    "transcript": ("transcript", True),
    "caption": ("caption", True),
    "event": ("event", False),
    "emotion": ("emotion", False),
    "label": ("label", False),
}
_ORIGINS: Mapping[str, Origin] = {"model": "model", "model_edited": "edited", "human": "human"}


class _Wire(BaseModel):
    model_config = ConfigDict(extra="ignore", hide_input_in_errors=True)


class _Recording(_Wire):
    id: UUID
    name: str
    status: str
    duration_s: float | None
    analyses: list[str]
    created_at: AwareDatetime
    updated_at: AwareDatetime


class _Annotation(_Wire):
    layer: str
    source: Literal["model", "model_edited", "human"]
    start_s: float
    end_s: float
    label: str | None = None
    confidence: float | None = None
    model_key: str | None = None
    speaker_id: UUID | None = None


class _Identity(_Wire):
    id: UUID
    name: str


class _Speaker(_Wire):
    id: UUID
    display_name: str | None = None
    identity: _Identity | None = None


class _Speakers(RootModel[list[_Speaker]]):
    model_config = ConfigDict(hide_input_in_errors=True)


class CursorPage(_Wire):
    """A page of a ``next_cursor`` list."""

    next_cursor: str | None = None


class _RecordingPage(CursorPage):
    items: list[_Recording]


class _AnnotationPage(CursorPage):
    items: list[_Annotation]


class _IdentityPage(CursorPage):
    items: list[_Identity]


class _Range(_Wire):
    start_s: float
    end_s: float
    score: float


class _Found(_Wire):
    id: UUID


class _Hit(_Wire):
    recording: _Found
    ranges: list[_Range]


class _SearchResults(_Wire):
    items: list[_Hit]


async def cursor_pages[M: CursorPage](
    http: ProducerHttp,
    template: str,
    model: type[M],
    *,
    path: Mapping[str, str] | None = None,
    params: Params,
) -> AsyncIterator[M]:
    """Every page of a ``next_cursor`` list. A cursor that repeats, or a list that never ends,
    is a :class:`ProducerShapeError`."""
    seen: set[str] = set()
    cursor: str | None = None
    for _ in range(MAX_PAGES):
        query = {**params, "cursor": cursor} if cursor else params
        page = await http.get(template, model, path=path, params=query)
        yield page
        cursor = page.next_cursor
        if cursor is None:
            return
        if cursor in seen:
            break
        seen.add(cursor)
    raise ProducerShapeError(f"{template}: the pages do not end")


def seconds(value: float) -> str:
    """A time for a URL: whole milliseconds, without trailing zeros."""
    return f"{value:.3f}".rstrip("0").rstrip(".")


def _item(mark: _Annotation, words: bool, speakers: Mapping[UUID, _Speaker]) -> ItemDoc | None:
    label = (mark.label or "").strip()
    if not label:
        return None
    speaker = speakers.get(mark.speaker_id) if mark.speaker_id else None
    identity = speaker.identity if speaker else None
    name = identity.name if identity else (speaker.display_name if speaker else None)
    return ItemDoc(
        start_s=mark.start_s,
        end_s=mark.end_s,
        text=label if words else "",
        label=None if words else label,
        speaker=name,
        person_external_id=str(identity.id) if identity else None,
        confidence=mark.confidence,
        origin=_ORIGINS[mark.source],
    )


def _tracks(
    marks: Iterable[_Annotation], speakers: Mapping[UUID, _Speaker]
) -> tuple[TrackDoc, ...]:
    grouped: dict[tuple[TrackKind, str], list[ItemDoc]] = {}
    for mark in marks:
        kind, words = _LAYERS[mark.layer]
        item = _item(mark, words, speakers)
        if item is not None:
            grouped.setdefault((kind, mark.model_key or ""), []).append(item)
    return tuple(
        TrackDoc(kind=kind, model=model, items=tuple(items))
        for (kind, model), items in grouped.items()
    )


class OpenAudioAdapter:
    """The one reader of OpenAudio."""

    key: ProducerKey = "openaudio"
    account = "library"

    def __init__(
        self, settings: PortalSettings, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        token = read_secret("oa_token")
        self._needs_token = token is not None
        headers: dict[str, str] = {}
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        if settings.oa_host_header:
            headers["Host"] = settings.oa_host_header
        self._http = ProducerHttp(
            str(settings.oa_url),
            Bounds(settings.oa_timeout_s, settings.oa_max_rps, settings.max_response_bytes),
            headers=headers,
            transport=transport,
        )

    async def enumerate(
        self, known_groups: Mapping[str, int]
    ) -> AsyncIterator[AssetRef | GroupRef]:
        """Every recording; there are no groups."""
        pages = cursor_pages(
            self._http, "/api/v1/recordings", _RecordingPage, params={"limit": PAGE_SIZE}
        )
        async for page in pages:
            for row in page.items:
                analyses = ",".join(sorted(row.analyses))
                yield AssetRef(
                    external_id=str(row.id),
                    kind="audio",
                    fingerprint=f"{row.updated_at.isoformat()}|{row.status}|{analyses}",
                )

    async def fetch(self, ref: AssetRef) -> AssetDoc:
        """The recording with its words, sounds, emotions, labels and captions."""
        path = {"recording_id": ref.external_id}
        row = await self._http.get("/api/v1/recordings/{recording_id}", _Recording, path=path)
        marks: list[_Annotation] = []
        pages = cursor_pages(
            self._http,
            "/api/v1/recordings/{recording_id}/annotations",
            _AnnotationPage,
            path=path,
            params={"limit": PAGE_SIZE},
        )
        async for page in pages:
            marks.extend(mark for mark in page.items if mark.layer in _LAYERS)
        speakers: dict[UUID, _Speaker] = {}
        if any(mark.speaker_id for mark in marks):
            found = await self._http.get(
                "/api/v1/recordings/{recording_id}/speakers", _Speakers, path=path
            )
            speakers = {speaker.id: speaker for speaker in found.root}
        try:
            return AssetDoc(
                external_id=str(row.id),
                kind="audio",
                title=row.name,
                duration_s=row.duration_s,
                captured_at=row.created_at,
                link={} if row.duration_s is None else {"duration_s": str(row.duration_s)},
                tracks=_tracks(marks, speakers),
            )
        except ValidationError as exc:
            # ``from None``: keep the recording's words out of the traceback.
            raise ProducerShapeError(f"recording: {exc.error_count()} bad field(s)") from None

    async def people(self) -> AsyncIterator[PersonDoc]:
        """The speaker identities."""
        pages = cursor_pages(
            self._http, "/api/v1/identities", _IdentityPage, params={"limit": PAGE_SIZE}
        )
        async for page in pages:
            for identity in page.items:
                if identity.name:
                    yield PersonDoc(external_id=str(identity.id), name=identity.name[:200])

    async def live_search(self, q: str, limit: int) -> list[LiveHit] | None:
        """Time ranges that sound like the words (CLAP), best first."""
        results = await self._http.get(
            "/api/v1/search",
            _SearchResults,
            params={"q": q, "limit": min(limit, SEARCH_LIMIT)},
        )
        ranked = sorted(
            ((hit.recording.id, span) for hit in results.items for span in hit.ranges),
            key=lambda pair: -pair[1].score,
        )
        try:
            return [
                LiveHit(
                    external_id=str(recording),
                    start_s=span.start_s,
                    end_s=span.end_s,
                    score=span.score,
                )
                for recording, span in ranked[:limit]
            ]
        except ValidationError as exc:
            raise ProducerShapeError(f"search: {exc.error_count()} bad field(s)") from None

    async def thumbnail(self, external_id: str) -> Thumbnail:
        """OpenAudio has no pictures."""
        raise ProducerNotFound("openaudio has no thumbnails")

    async def media(self, asset: AssetLink, t: float | None) -> MediaLink | None:
        """An excerpt that starts at the moment; None when the length is unknown, or when the app
        asks for a token, which a browser's player cannot send."""
        try:
            duration = float(asset.link.get("duration_s", ""))
        except ValueError:
            return None
        if self._needs_token or not math.isfinite(duration) or duration <= 0:
            return None
        # The app refuses a range outside the recording, so keep one second before its end.
        start = math.floor(min(max(t or 0.0, 0.0), max(duration - 1, 0.0)) * 1000) / 1000
        end = math.floor(min(start + EXCERPT_S, duration) * 1000) / 1000
        path = (
            f"/api/v1/recordings/{quote(asset.external_id, safe='')}/excerpt"
            f"?start_s={seconds(start)}&end_s={seconds(end)}"
        )
        return MediaLink(kind="audio", url=AppPath(app_id=self.key, path=path))

    def open_link(self, asset: AssetLink, t: float | None) -> AppPath:
        """The recording's page in the app's web UI (``frontend/src/routes/r/[id]``)."""
        path = f"/r/{quote(asset.external_id, safe='')}"
        if t is not None:
            path += f"?t={seconds(max(t, 0.0))}"
        return AppPath(app_id=self.key, path=path)

    async def aclose(self) -> None:
        """Close the HTTP client."""
        await self._http.aclose()


def create_adapters(settings: PortalSettings) -> list[OpenAudioAdapter]:
    """OpenAudio has no accounts: one adapter reads everything it has."""
    return [OpenAudioAdapter(settings)]
