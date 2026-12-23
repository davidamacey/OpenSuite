"""The ring detector (OpenRingDetector), read through its ``/api`` GET routes
(``ring_detector/api``: ``events.py``, ``house.py``, ``settings.py``).

One adapter for the house, with the read-only token in the secret ``ring_read_token``
(``OPENSUITE_RING_READ_TOKEN_FILE``); without the file the detector is not read. Two things are
assets: a visit (a named person or vehicle was there, from when to when) and an event (one camera
clip). Their identifiers are ``visit:<uuid>`` and ``event:<uuid>``.

The words carry the place (``OPENSUITE_RING_PLACE``), the camera, the names and the time on the
house's clock, which ``/api/system`` names. The detector's own search is not asked: for a question
it answers with clips that only look alike. Pictures need the token, so a browser gets thumbnails
through the portal and nothing plays directly from the app.
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import AsyncIterator, Mapping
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
    GroupRef,
    ItemDoc,
    LiveHit,
    MediaLink,
    PersonDoc,
    ProducerKey,
    Thumbnail,
    TrackDoc,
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


class _VisitDetail(_Visit):
    notes: str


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
        self._http = ProducerHttp(
            str(settings.ring_url),
            Bounds(settings.ring_timeout_s, settings.ring_max_rps, settings.max_response_bytes),
            headers={"Authorization": f"Bearer {token}"},
            transport=transport,
        )

    async def enumerate(
        self, known_groups: Mapping[str, int]
    ) -> AsyncIterator[AssetRef | GroupRef]:
        """Every visit, then every event: a first pass that runs out of time has the visits."""
        visits = cursor_pages(self._http, "/api/visits", _VisitPage, params={"limit": PAGE_SIZE})
        async for visit_page in visits:
            for visit in visit_page.items:
                yield self._ref(f"visit:{visit.uuid}", "video", visit)
        events = cursor_pages(self._http, "/api/events", _EventPage, params={"limit": PAGE_SIZE})
        async for event_page in events:
            for event in event_page.items:
                yield self._ref(f"event:{event.uuid}", _event_kind(event.has_clip), event)

    def _ref(self, external_id: str, kind: AssetKind, row: _Wire) -> AssetRef:
        # The place is part of the words, so a new place name indexes everything again.
        seen = f"{self._place}\n{row.model_dump_json()}"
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
        person = str(visit.subject_uuid)
        return AssetDoc(
            external_id=f"visit:{visit.uuid}",
            kind="video",
            title=(
                f"{visit.subject} {where}"
                if self._place
                else f"{visit.subject} ({visit.camera} camera)"
            ),
            captured_at=visit.arrived_at,
            tracks=(
                TrackDoc(
                    kind="caption",
                    items=tuple(ItemDoc(text=text, person_external_id=person) for text in said),
                ),
            ),
        )

    def _event_doc(self, event: _EventDetail, zone: ZoneInfo) -> AssetDoc:
        who = _who(event)
        at = f" at {self._place}" if self._place else ""
        sentence = (
            f"{who}{at}, seen by the {event.camera} camera on {_when(event.occurred_at, zone)}."
        )
        ids = {
            found.subject: str(found.subject_uuid)
            for frame in event.frames
            for found in frame.detections
            if found.subject and found.subject_uuid
        }
        marks = [
            *(ItemDoc(label=name, person_external_id=ids.get(name)) for name in event.subjects),
            *(ItemDoc(label=word) for word in (event.category, *event.alerts)),
        ]
        seen = tuple(ItemDoc(label=thing) for thing in event.labels)
        tracks = [
            TrackDoc(
                kind="caption",
                items=(ItemDoc(text=" ".join(filter(None, (sentence, event.summary)))),),
            ),
            TrackDoc(kind="label", items=tuple(marks)),
        ]
        if seen:
            tracks.append(TrackDoc(kind="object", items=seen))
        return AssetDoc(
            external_id=f"event:{event.uuid}",
            kind=_event_kind(event.has_clip),
            title=f"{who}{at} ({event.camera} camera)",
            duration_s=event.duration_s,
            captured_at=event.occurred_at,
            tracks=tuple(tracks),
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
        """An event's poster; for a visit, the poster of its arrival (or else its departure)."""
        kind, _, uuid = external_id.partition(":")
        if kind == "visit":
            visit = await self._visit(uuid)
            event = visit.arrival_event or visit.departure_event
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
