"""Reads OpenTranscribe through one reader account's current API.

Routes and shapes: transcribe-app ``release/v0.7.0`` (faa65767ef), under ``backend/app/``:
``api/endpoints/auth/login.py``, ``api/endpoints/files/{listing,single_file,segments,
media_delivery}.py``, ``api/endpoints/summaries/summary_access.py``,
``api/endpoints/speakers/speaker_profiles.py``. There is no token refresh here: the adapter signs
in again.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator, Mapping
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote
from uuid import UUID

import httpx
from pydantic import AliasChoices, BaseModel, Field, SecretStr

from ..settings import PortalSettings
from .base import (
    AssetSkipped,
    ProducerAdapter,
    ProducerAuthFailed,
    ProducerNotFound,
    ProducerShapeError,
)
from .http import Bounds, Params, ProducerHttp
from .models import (
    THUMBNAIL_MAX_BYTES,
    AppPath,
    AssetDoc,
    AssetKind,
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
)

log = logging.getLogger(__name__)

SIGN_IN_PATH = "/api/auth/login"
ACCOUNT = "reader"
FILE_PAGE = 100
SEGMENT_PAGE = 500
PROFILE_PAGE = 100
# A bound on every cursor loop; far above a household library.
MAX_PAGES = 10_000
TOKEN_MARGIN_S = 60
DEFAULT_TOKEN_LIFETIME_S = 3600
# OpenTranscribe locks an account after a few wrong passwords: wait before trying one again.
SIGN_IN_PAUSE_S = 900

# core/enums.py::FileStatus values whose transcript is still to come or being rewritten.
IN_PROGRESS = frozenset({"pending", "queued", "downloading", "processing", "cancelling"})
# Diarization labels and the "no attribution" label are not names (utils/speaker_labels.py).
_NOT_A_NAME = re.compile(r"SPEAKER_\d+|Unknown Speaker")

# Summary JSON is whatever the prompt asked for (core/default_prompts.py is the default shape).
_SECTION_LABELS = {
    "bluf": "In short",
    "brief_summary": "Summary",
    "major_topics": "Topic",
    "key_decisions": "Decision",
    "action_items": "Action item",
    "follow_up_items": "Follow-up",
}
_NOT_SECTIONS = frozenset({"metadata", "content_type_detected", "speakers_analysis"})
_NOT_WORDS = frozenset(
    {"timestamp", "mentioned_timestamp", "timestamp_range", "priority", "importance"}
)
MAX_SUMMARY_ITEMS = 200
MAX_SUMMARY_CHARS = 2000
MAX_SUMMARY_DEPTH = 4


class _Token(BaseModel):
    # None when the account owes a second factor.
    access_token: SecretStr | None = None
    expires_in: int | None = None


class _Page(BaseModel):
    # Required: a renamed field must fail, not end the enumeration after one page.
    next_cursor: str | None = Field(
        validation_alias=AliasChoices("next_cursor", "next_segment_cursor")
    )


class _File(BaseModel):
    uuid: UUID
    filename: str
    title: str | None = None
    duration: float | None = None
    status: str
    content_type: str | None = None
    upload_time: datetime
    recorded_date: datetime | None = None


class _FilePage(_Page):
    items: list[_File]


class _Speaker(BaseModel):
    profile_id: UUID | None = None


class _Segment(BaseModel):
    start_time: float
    end_time: float
    text: str
    speaker: _Speaker | None = None
    resolved_speaker_name: str | None = None


class _SegmentPage(_Page):
    transcript_segments: list[_Segment]
    redaction_pending: bool = False


class _Summary(BaseModel):
    summary_data: dict[str, Any]


class _Profile(BaseModel):
    uuid: UUID
    name: str | None = None


class _ProfilePage(_Page):
    items: list[_Profile]


def _title(file: _File) -> str:
    return file.title or file.filename


def _kind(file: _File) -> AssetKind:
    return "video" if (file.content_type or "").startswith("video/") else "recording"


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _fingerprint(file: _File) -> str:
    # The title is last so that cutting a very long one hides no other field.
    return f"{file.status}|{file.duration}|{file.upload_time.isoformat()}|{_title(file)}"[:1000]


def _name(value: str | None) -> str | None:
    name = (value or "").strip()
    return None if not name or _NOT_A_NAME.fullmatch(name) else name[:200]


def _item(segment: _Segment) -> ItemDoc:
    start = max(0.0, segment.start_time)
    person = segment.speaker.profile_id if segment.speaker else None
    return ItemDoc(
        start_s=start,
        end_s=max(start, segment.end_time),
        text=segment.text.strip(),
        speaker=_name(segment.resolved_speaker_name),
        person_external_id=str(person) if person else None,
    )


def _words(value: object, depth: int = 0) -> Iterator[str]:
    """Every piece of prose in a part of a summary."""
    if isinstance(value, str):
        text = value.strip()
        if text and text.lower() != "not specified":
            yield text
    elif depth < MAX_SUMMARY_DEPTH and isinstance(value, list):
        for entry in value:
            yield from _words(entry, depth + 1)
    elif depth < MAX_SUMMARY_DEPTH and isinstance(value, dict):
        for key, entry in value.items():
            if key not in _NOT_WORDS:
                yield from _words(entry, depth + 1)


def _summary_items(data: Mapping[str, Any]) -> tuple[ItemDoc, ...]:
    """One untimed item per entry of each section: the known sections first."""
    ordered = [key for key in _SECTION_LABELS if key in data]
    ordered += [key for key in data if key not in _SECTION_LABELS and key not in _NOT_SECTIONS]
    items: list[ItemDoc] = []
    for key in ordered:
        label = _SECTION_LABELS.get(key) or key.replace("_", " ").strip().capitalize()
        value = data[key]
        for entry in value if isinstance(value, list) else [value]:
            text = "; ".join(_words(entry))[:MAX_SUMMARY_CHARS]
            if text:
                items.append(ItemDoc(text=text, label=label))
    return tuple(items[:MAX_SUMMARY_ITEMS])


def _seconds(value: float) -> str:
    return f"{value:.3f}".rstrip("0").rstrip(".")


class OpenTranscribeAdapter:
    """One reader account: what has been shared with it is what is indexed."""

    key: ProducerKey = "opentranscribe"
    account = ACCOUNT

    def __init__(self, http: ProducerHttp, username: str, password: SecretStr) -> None:
        self._http = http
        self._username = username
        self._password = password
        self._token: SecretStr | None = None
        self._token_until = 0.0
        self._paused_until = 0.0
        self._sign_in_lock = asyncio.Lock()

    async def enumerate(
        self, known_groups: Mapping[str, int]
    ) -> AsyncIterator[AssetRef | GroupRef]:
        """Every file the account sees. There are no groups: the listing is always whole."""
        params: Params = {"ownership": "all", "sort_by": "upload_time", "limit": FILE_PAGE}
        async for page in self._pages("/api/files", _FilePage, params, "cursor"):
            for file in page.items:
                yield AssetRef(
                    external_id=str(file.uuid), kind=_kind(file), fingerprint=_fingerprint(file)
                )

    async def fetch(self, ref: AssetRef) -> AssetDoc:
        """The file's fields, transcript and summary.

        Raises:
            AssetSkipped: the file is still being processed or waits for redaction.
        """
        path = {"file_uuid": ref.external_id}
        file = await self._get(
            "/api/files/{file_uuid}", _File, path=path, params={"segment_limit": 1}
        )
        if file.status in IN_PROGRESS:
            raise AssetSkipped("the file is still being processed")
        tracks = (
            TrackDoc(kind="transcript", items=await self._transcript(path)),
            TrackDoc(kind="summary", items=await self._summary(path)),
        )
        return AssetDoc(
            external_id=ref.external_id,
            kind=_kind(file),
            title=_title(file),
            duration_s=None if file.duration is None else max(0.0, file.duration),
            captured_at=_aware(file.recorded_date or file.upload_time),
            tracks=tracks,
        )

    async def people(self) -> AsyncIterator[PersonDoc]:
        """Every speaker profile the account sees."""
        pages = self._pages(
            "/api/speaker-profiles/profiles", _ProfilePage, {"limit": PROFILE_PAGE}, "cursor"
        )
        async for page in pages:
            for profile in page.items:
                if name := _name(profile.name):
                    yield PersonDoc(external_id=str(profile.uuid), name=name)

    async def live_search(self, q: str, limit: int) -> list[LiveHit] | None:
        """None: the local index covers transcripts, and OT's search is limited per account."""
        return None

    async def thumbnail(self, external_id: str) -> Thumbnail:
        """The file's picture, through the API (its signed URL is on the web's origin)."""
        content, media_type = await self._signed(
            lambda headers: self._http.get_bytes(
                "/api/files/{file_uuid}/thumbnail",
                path={"file_uuid": external_id},
                headers=headers,
                max_bytes=THUMBNAIL_MAX_BYTES,
            )
        )
        try:
            return Thumbnail.model_validate({"content": content, "content_type": media_type})
        except ValueError:
            raise ProducerShapeError("thumbnail: not a supported image") from None

    async def media(self, asset: AssetLink, t: float | None) -> MediaLink | None:
        """None: the preview shows the transcript and the Open link.

        ``/stream-url`` gives a signed URL on OpenTranscribe's web origin, whose nginx sends
        ``Cross-Origin-Resource-Policy: same-origin`` on it (``frontend/nginx.conf``), so a player
        on the portal's page is refused by the browser.
        """
        return None

    def open_link(self, asset: AssetLink, t: float | None) -> AppPath:
        """The file's page; ``?t=`` seeks (``frontend/src/lib/fileDetail/deepLinks.ts``)."""
        path = f"/files/{quote(asset.external_id, safe='')}"
        if t is not None:
            path += f"?t={_seconds(t)}"
        return AppPath(app_id=self.key, path=path)

    async def aclose(self) -> None:
        """Close the HTTP client."""
        await self._http.aclose()

    async def _transcript(self, path: Mapping[str, str]) -> tuple[ItemDoc, ...]:
        items: list[ItemDoc] = []
        pages = self._pages(
            "/api/files/{file_uuid}/segments",
            _SegmentPage,
            {"segment_limit": SEGMENT_PAGE},
            "segment_cursor",
            path=path,
        )
        async for page in pages:
            if page.redaction_pending:
                raise AssetSkipped("redaction is pending")
            items.extend(_item(s) for s in page.transcript_segments if s.text.strip())
        return tuple(items)

    async def _summary(self, path: Mapping[str, str]) -> tuple[ItemDoc, ...]:
        try:
            summary = await self._get("/api/files/{file_uuid}/summary", _Summary, path=path)
        except ProducerNotFound:
            return ()
        return _summary_items(summary.summary_data)

    async def _pages[P: _Page](
        self,
        template: str,
        model: type[P],
        params: Params,
        cursor_name: str,
        *,
        path: Mapping[str, str] | None = None,
    ) -> AsyncIterator[P]:
        cursor: str | None = None
        seen: set[str] = set()
        while True:
            query = {**params, cursor_name: cursor} if cursor else params
            page = await self._get(template, model, path=path, params=query)
            yield page
            cursor = page.next_cursor
            if cursor is None:
                return
            if cursor in seen or len(seen) >= MAX_PAGES:
                raise ProducerShapeError(f"{template}: the paging does not end")
            seen.add(cursor)

    async def _get[M: BaseModel](
        self,
        template: str,
        model: type[M],
        *,
        path: Mapping[str, str] | None = None,
        params: Params | None = None,
    ) -> M:
        return await self._signed(
            lambda headers: self._http.get(
                template, model, path=path, params=params, headers=headers
            )
        )

    async def _signed[R](self, read: Callable[[Mapping[str, str]], Awaitable[R]]) -> R:
        """Run a read with the token; if it is refused, sign in once more and repeat it."""
        token = await self._bearer()
        try:
            return await read({"Authorization": f"Bearer {token.get_secret_value()}"})
        except ProducerAuthFailed:
            token = await self._bearer(refused=token)
            return await read({"Authorization": f"Bearer {token.get_secret_value()}"})

    async def _bearer(self, *, refused: SecretStr | None = None) -> SecretStr:
        """The current token, signing in when there is none, it is old, or it was refused."""
        async with self._sign_in_lock:
            # Another reader may already have replaced the refused one: then use theirs.
            if (
                self._token is not None
                and self._token is not refused
                and time.monotonic() < self._token_until
            ):
                return self._token
            if time.monotonic() < self._paused_until:
                raise ProducerAuthFailed("the sign-in was refused a short while ago")
            try:
                token, lifetime = await self._sign_in()
            except ProducerAuthFailed:
                self._paused_until = time.monotonic() + SIGN_IN_PAUSE_S
                raise
            self._token = token
            self._token_until = time.monotonic() + max(0, lifetime - TOKEN_MARGIN_S)
            return self._token

    async def _sign_in(self) -> tuple[SecretStr, int]:
        """A new token and its lifetime in seconds."""
        form = {"username": self._username, "password": self._password.get_secret_value()}
        answer = await self._http.post_form(SIGN_IN_PATH, form, _Token)
        if answer.access_token is None:
            raise ProducerAuthFailed("the sign-in gave no token (a second factor?)")
        return answer.access_token, answer.expires_in or DEFAULT_TOKEN_LIFETIME_S


def create_adapters(
    settings: PortalSettings, *, transport: httpx.AsyncBaseTransport | None = None
) -> list[ProducerAdapter]:
    """The reader account's adapter, or none while no user name is set.

    Raises:
        MissingSecretError: there is a user name and no password.
    """
    if not settings.ot_username:
        log.warning("OpenTranscribe is enabled but has no user name: it is not read")
        return []
    password = SecretStr(settings.secret("ot_password"))
    http = ProducerHttp(
        str(settings.ot_url),
        Bounds(
            timeout_s=settings.ot_timeout_s,
            max_rps=settings.ot_max_rps,
            max_response_bytes=settings.max_response_bytes,
        ),
        post_paths=(SIGN_IN_PATH,),
        transport=transport,
    )
    return [OpenTranscribeAdapter(http, settings.ot_username, password)]
