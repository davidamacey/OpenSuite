"""The ring detector (OpenRingDetector), read through its ``/api`` GET routes
(``ring_detector/api``: ``events.py``, ``house.py``, ``settings.py``).

One adapter for the house, with the read-only token in the secret ``ring_read_token``
(``OPENSUITE_RING_READ_TOKEN_FILE``); without the file the detector is not read. Two things are
assets: a visit (a named person or vehicle was there, from when to when) and an event (one camera
clip). Their identifiers are ``visit:<uuid>`` and ``event:<uuid>``.

One moment is one asset: an event whose named subjects were all on a visit at its time (the
detector's own rule for the visits of a clip) is not one itself. Each of those visits says what it
saw. Events without a name, or outside every visit, stay.

The words carry the place (``OPENSUITE_RING_PLACE``), the camera, the names and the time on the
house's clock, which ``/api/system`` names. The detector's own search is not asked: for a question
it answers with clips that only look alike. Pictures need the token, so a browser gets thumbnails
through the portal and nothing plays directly from the app.
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import AsyncIterator, Mapping, Sequence
from datetime import datetime
from typing import Literal
from urllib.parse import quote
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, RootModel, ValidationError

from ..settings import PortalSettings, read_secret
from .base import ProducerNotFound, ProducerShapeError
from .http import Bounds, Params, ProducerHttp
from .models import (
    THUMBNAIL_MAX_BYTES,
    AppPath,
    AssetDoc,
    AssetKind,
    AssetLink,
    AssetRef,
    CameraDoc,
    FoldedRef,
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
from .openaudio import CursorPage, cursor_pages

log = logging.getLogger(__name__)

PAGE_SIZE = 100  # the most ``/events`` and ``/visits`` give
THUMBNAIL_WIDTH = 720


class _Wire(BaseModel):
    model_config = ConfigDict(extra="ignore", hide_input_in_errors=True)


class _Event(_Wire):
    uuid: UUID
    camera: str
    kind: Literal["motion", "ding"]
    occurred_at: AwareDatetime
    category: str
    labels: dict[str, int]
    subjects: list[str]
    alerts: list[str]
    summary: str | None
    has_clip: bool
    has_poster: bool
    duration_s: float | None


class _Detection(_Wire):
    subject_uuid: UUID | None
    subject: str | None


class _Frame(_Wire):
    detections: list[_Detection]


class _EventDetail(_Event):
    frames: list[_Frame]


class _Visit(_Wire):
    uuid: UUID
    subject: str
    subject_uuid: UUID
    camera: str
    arrived_at: AwareDatetime
    last_seen_at: AwareDatetime
    departed_at: AwareDatetime | None
    arrival_event: UUID | None
    departure_event: UUID | None


class _VisitRow(_Visit):
    notes_preview: str


class _VisitClip(_Wire):
    uuid: UUID
    has_poster: bool
    shows_subject: bool


class _VisitDetail(_Visit):
    notes: str
    clips: list[_VisitClip]


class _Page(CursorPage):
    next_cursor: str | None = Field(default=None, validation_alias="next")


class _EventPage(_Page):
    items: list[_Event]


class _VisitPage(_Page):
    items: list[_VisitRow]


class _CameraPicture(_Wire):
    at: AwareDatetime
    event: UUID | None


class _Camera(_Wire):
    uuid: UUID
    name: str
    picture: _CameraPicture | None


class _Overview(_Wire):
    """``/api/overview``: the one route that says which picture of a camera is the newest."""

    cameras: list[_Camera]


class _Subject(_Wire):
    uuid: UUID
    name: str


class _Subjects(RootModel[list[_Subject]]):
    model_config = ConfigDict(hide_input_in_errors=True)


class _System(_Wire):
    timezone: str


def _event_kind(has_clip: bool) -> AssetKind:
    return "video" if has_clip else "photo"


def _who(event: _Event) -> str:
    seen = event.subjects or list(event.labels)
    return " and ".join(seen) or ("doorbell" if event.kind == "ding" else "motion")


def _when(moment: datetime, zone: ZoneInfo) -> str:
    local = moment.astimezone(zone)
    return f"{local:%A} {local.day} {local:%B %Y} at {local:%H:%M}"


def _holding(event: _Event, visits: Mapping[str, Sequence[_Visit]]) -> tuple[str, ...]:
    """The visits that hold the event; none unless everyone it names was on one."""
    found: list[str] = []
    for name in event.subjects:
        during = [
            f"visit:{visit.uuid}"
            for visit in visits.get(name, ())
            if visit.arrived_at <= event.occurred_at
            and (visit.departed_at is None or event.occurred_at <= visit.departed_at)
        ]
        if not during:
            return ()
        found += during
    return tuple(dict.fromkeys(found))


def _marks(events: Sequence[_Event], ids: Mapping[str, str]) -> tuple[ItemDoc, ...]:
    """The names, categories and alerts of these events, each once."""
    names = dict.fromkeys(name for event in events for name in event.subjects)
    words = dict.fromkeys(w for event in events for w in (event.category, *event.alerts))
    return (
        *(ItemDoc(label=name, person_external_id=ids.get(name)) for name in names),
        *(ItemDoc(label=word) for word in words),
    )


def _things(events: Sequence[_Event]) -> tuple[ItemDoc, ...]:
    return tuple(ItemDoc(label=t) for t in dict.fromkeys(t for e in events for t in e.labels))


def _tracks(
    said: Sequence[ItemDoc], marks: tuple[ItemDoc, ...], seen: tuple[ItemDoc, ...]
) -> tuple[TrackDoc, ...]:
    kinds: tuple[tuple[TrackKind, tuple[ItemDoc, ...]], ...] = (
        ("caption", tuple(said)),
        ("label", marks),
        ("object", seen),
    )
    return tuple(TrackDoc(kind=kind, items=items) for kind, items in kinds if items)


class RingAdapter:
    """The one reader of the ring detector."""

    key: ProducerKey = "ring-detector"
    account = "house"

    def __init__(
        self,
        settings: PortalSettings,
        token: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._place = settings.ring_place.strip()
        self._zone: ZoneInfo | None = None
        self._folded: dict[str, list[_Event]] = {}  # by visit, as the last listing showed
        self._http = ProducerHttp(
            str(settings.ring_url),
            Bounds(settings.ring_timeout_s, settings.ring_max_rps, settings.max_response_bytes),
            headers={"Authorization": f"Bearer {token}"},
            transport=transport,
        )

    async def enumerate(
        self, known_groups: Mapping[str, int]
    ) -> AsyncIterator[AssetRef | GroupRef | FoldedRef]:
        """Every visit, then every event: a first pass that runs out of time has the visits.

        Both lists are read before the first is given: a visit's words include its events.
        """
        visits: list[_VisitRow] = []
        async for visit_page in cursor_pages(
            self._http, "/api/visits", _VisitPage, params={"limit": PAGE_SIZE}
        ):
            visits += visit_page.items
        by_subject: dict[str, list[_VisitRow]] = {}
        for visit in visits:
            by_subject.setdefault(visit.subject, []).append(visit)

        self._folded = {}
        alone: list[_Event] = []
        folded: list[FoldedRef] = []
        async for event_page in cursor_pages(
            self._http, "/api/events", _EventPage, params={"limit": PAGE_SIZE}
        ):
            for event in event_page.items:
                into = _holding(event, by_subject)
                if not into:
                    alone.append(event)
                    continue
                folded.append(FoldedRef(external_id=f"event:{event.uuid}", into=into))
                for visit_id in into:
                    self._folded.setdefault(visit_id, []).append(event)

        for visit in visits:
            external_id = f"visit:{visit.uuid}"
            yield self._ref(external_id, "video", visit, *self._events_of(external_id))
        for event in alone:
            yield self._ref(f"event:{event.uuid}", _event_kind(event.has_clip), event)
        for entry in folded:
            yield entry

    def _events_of(self, external_id: str) -> list[_Event]:
        """The events folded into a visit, oldest first."""
        return sorted(self._folded.get(external_id, ()), key=lambda e: (e.occurred_at, e.uuid))

    def _ref(self, external_id: str, kind: AssetKind, *rows: _Wire) -> AssetRef:
        # The place is part of the words, so a new place name indexes everything again.
        seen = "\n".join([self._place, *(row.model_dump_json() for row in rows)])
        fingerprint = hashlib.sha256(seen.encode()).hexdigest()
        return AssetRef(external_id=external_id, kind=kind, fingerprint=fingerprint)

    async def fetch(self, ref: AssetRef) -> AssetDoc:
        """A visit's stay, or an event's description, names and things seen."""
        kind, _, uuid = ref.external_id.partition(":")
        if kind == "visit":
            visit = await self._visit(uuid)
            zone = await self._house_zone()
        elif kind == "event":
            event = await self._http.get("/api/events/{uuid}", _EventDetail, path={"uuid": uuid})
            zone = await self._house_zone()
        else:
            raise ProducerShapeError("unknown identifier")
        try:
            if kind == "visit":
                return self._visit_doc(visit, zone)
            return self._event_doc(event, zone)
        except ValidationError as exc:
            # ``from None``: keep names and descriptions out of the traceback.
            raise ProducerShapeError(f"{kind}: {exc.error_count()} bad field(s)") from None

    async def _visit(self, uuid: str) -> _VisitDetail:
        return await self._http.get("/api/visits/{uuid}", _VisitDetail, path={"uuid": uuid})

    async def _house_zone(self) -> ZoneInfo:
        if self._zone is None:
            system = await self._http.get("/api/system", _System)
            try:
                self._zone = ZoneInfo(system.timezone)
            except (ZoneInfoNotFoundError, ValueError):
                raise ProducerShapeError("the detector's time zone is unknown") from None
        return self._zone

    def _event_said(self, event: _Event, zone: ZoneInfo) -> str:
        at = f" at {self._place}" if self._place else ""
        sentence = (
            f"{_who(event)}{at}, seen by the {event.camera} camera on "
            f"{_when(event.occurred_at, zone)}."
        )
        return " ".join(filter(None, (sentence, event.summary)))

    def _visit_doc(self, visit: _VisitDetail, zone: ZoneInfo) -> AssetDoc:
        where = f"at {self._place}" if self._place else "there"
        if visit.departed_at:
            end = f"left {_when(visit.departed_at, zone)}"
        else:
            end = f"still there when last seen {_when(visit.last_seen_at, zone)}"
        said = [
            f"{visit.subject} was {where}, seen by the {visit.camera} camera: "
            f"arrived {_when(visit.arrived_at, zone)}, {end}."
        ]
        if visit.notes.strip():
            at = f" at {self._place}" if self._place else ""
            said.append(f"Note on the visit of {visit.subject}{at}: {visit.notes.strip()}")
        external_id = f"visit:{visit.uuid}"
        events = self._events_of(external_id)
        said += [self._event_said(event, zone) for event in events]
        person = str(visit.subject_uuid)
        return AssetDoc(
            external_id=external_id,
            kind="video",
            title=(
                f"{visit.subject} {where}"
                if self._place
                else f"{visit.subject} ({visit.camera} camera)"
            ),
            captured_at=visit.arrived_at,
            tracks=_tracks(
                [ItemDoc(text=text, person_external_id=person) for text in said],
                _marks(events, {visit.subject: person}),
                _things(events),
            ),
        )

    def _event_doc(self, event: _EventDetail, zone: ZoneInfo) -> AssetDoc:
        who = _who(event)
        at = f" at {self._place}" if self._place else ""
        ids = {
            found.subject: str(found.subject_uuid)
            for frame in event.frames
            for found in frame.detections
            if found.subject and found.subject_uuid
        }
        return AssetDoc(
            external_id=f"event:{event.uuid}",
            kind=_event_kind(event.has_clip),
            title=f"{who}{at} ({event.camera} camera)",
            duration_s=event.duration_s,
            captured_at=event.occurred_at,
            tracks=_tracks(
                [ItemDoc(text=self._event_said(event, zone))],
                _marks([event], ids),
                _things([event]),
            ),
        )

    async def people(self) -> AsyncIterator[PersonDoc]:
        """The named people and vehicles."""
        subjects = await self._http.get("/api/subjects", _Subjects)
        for subject in subjects.root:
            if subject.name:
                yield PersonDoc(external_id=str(subject.uuid), name=subject.name[:200])

    async def live_search(self, q: str, limit: int) -> list[LiveHit] | None:
        """None: see the module's description."""
        return None

    async def thumbnail(self, external_id: str) -> Thumbnail:
        """An event's poster; for a visit, that of its arrival, departure or first clip of it."""
        kind, _, uuid = external_id.partition(":")
        if kind == "visit":
            visit = await self._visit(uuid)
            shown = (c.uuid for c in visit.clips if c.shows_subject and c.has_poster)
            event = visit.arrival_event or visit.departure_event or next(shown, None)
            if event is None:
                raise ProducerNotFound("the visit has no picture")
            uuid = str(event)
        return await self._jpeg(
            "/api/events/{uuid}/poster",
            uuid,
            params={"w": THUMBNAIL_WIDTH},
            max_bytes=THUMBNAIL_MAX_BYTES,
        )

    async def _jpeg(
        self,
        template: str,
        uuid: str,
        *,
        params: Params | None = None,
        max_bytes: int | None = None,
    ) -> Thumbnail:
        content, media_type = await self._http.get_bytes(
            template, path={"uuid": uuid}, params=params, max_bytes=max_bytes
        )
        if not content or media_type != "image/jpeg":
            raise ProducerShapeError("the picture is not a JPEG")
        return Thumbnail(content=content, content_type="image/jpeg")

    async def cameras(self) -> list[CameraDoc]:
        """Every camera with its newest picture's time. Nothing is asked of a camera."""
        overview = await self._http.get("/api/overview", _Overview)
        try:
            return [
                CameraDoc(
                    id=camera.uuid,
                    name=camera.name,
                    picture_at=camera.picture.at if camera.picture else None,
                    picture_event=camera.picture.event if camera.picture else None,
                )
                for camera in overview.cameras
            ]
        except ValidationError as exc:
            raise ProducerShapeError(f"cameras: {exc.error_count()} bad field(s)") from None

    async def camera_picture(self, camera: UUID, event: UUID | None) -> Thumbnail:
        """The whole picture: a clip's poster, else the last snapshot that was taken."""
        if event:
            return await self._jpeg("/api/events/{uuid}/poster", str(event))
        return await self._jpeg("/api/cameras/{uuid}/snapshot", str(camera))

    async def media(self, asset: AssetLink, t: float | None) -> MediaLink | None:
        """None: the app gives a clip only to a request that carries a credential."""
        return None

    def open_link(self, asset: AssetLink, t: float | None) -> AppPath:
        """The event's or visit's page in the detector's web app, which has no time to seek."""
        kind, _, uuid = asset.external_id.partition(":")
        page = "visits" if kind == "visit" else "events"
        return AppPath(app_id=self.key, path=f"/{page}/{quote(uuid, safe='')}")

    async def aclose(self) -> None:
        """Close the HTTP client."""
        await self._http.aclose()


def create_adapters(settings: PortalSettings) -> list[RingAdapter]:
    """One adapter for the house, or none while the read token is not there."""
    token = read_secret("ring_read_token")
    if token is None:
        log.warning("ring-detector is not read: secret ring_read_token is not set")
        return []
    return [RingAdapter(settings, token)]
