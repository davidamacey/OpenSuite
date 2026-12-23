"""The portal's wire models. The frontend's types are generated from these."""

from __future__ import annotations

from datetime import date, datetime
from typing import ClassVar, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator

from .errors import ErrorCode
from .producers.models import AssetKind, ProducerKey, TrackKind

# The facet chips of the results page.
SearchKind = Literal["said", "sound", "photo", "video", "face", "text", "doc"]
# Why a moment matched.
Reason = Literal["said", "summary", "sound", "label", "face", "object", "text", "title", "doc"]
ItemKind = TrackKind | Literal["title"]
SourceState = Literal["never", "ok", "backing_off", "auth_failed", "delete_guard"]

MAX_QUERY_CHARS = 200


class ErrorEnvelope(BaseModel):
    """A refused request."""

    code: ErrorCode
    message: str


class SessionIn(BaseModel):
    """Sign in with the household passphrase."""

    model_config = ConfigDict(hide_input_in_errors=True)

    passphrase: SecretStr = Field(min_length=1, max_length=200)


class SessionOut(BaseModel):
    """A signed-in session; the web keeps the token in its cookie."""

    token: str
    expires_at: datetime


class SearchFilters(BaseModel):
    """What narrows a search or a question."""

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)

    kind: list[SearchKind] = Field(default_factory=list, max_length=7)
    app: ProducerKey | None = None
    date_from: date | None = Field(default=None, alias="from")
    date_to: date | None = Field(default=None, alias="to")
    speaker: str | None = Field(default=None, min_length=1, max_length=200)

    @model_validator(mode="after")
    def _dates_in_order(self) -> Self:
        if self.date_from and self.date_to and self.date_to < self.date_from:
            raise ValueError("to is before from")
        return self


class SearchParams(SearchFilters):
    """The query string of a search."""

    q: str = Field(min_length=1, max_length=MAX_QUERY_CHARS)
    cursor: str | None = Field(default=None, max_length=512)
    limit: int | None = Field(default=None, ge=1, le=50)


class AssetOut(BaseModel):
    """An indexed recording, sound, photo or video."""

    id: UUID
    app: ProducerKey
    kind: AssetKind
    title: str
    duration_s: float | None
    captured_at: datetime | None


class MomentOut(BaseModel):
    """A place in an asset that matched.

    ``marks`` are the matched character ranges of ``snippet``. ``open`` is None when the app is
    not in the app list.
    """

    key: str
    asset: AssetOut
    start_s: float
    end_s: float
    snippet: str
    marks: list[tuple[int, int]]
    reasons: list[Reason]
    speaker: str | None
    person: str | None
    has_thumbnail: bool
    open: str | None


class FacetOut(BaseModel):
    """One value of a facet and how many of the top results have it."""

    value: str
    count: int


class FacetsOut(BaseModel):
    """Counted over the fused candidates, not over the whole index."""

    kind: list[FacetOut]
    app: list[FacetOut]
    year: list[FacetOut]
    speaker: list[FacetOut]


class SearchOut(BaseModel):
    """One page of moments. ``partial`` names the producers whose live search did not answer."""

    moments: list[MomentOut]
    facets: FacetsOut
    partial: list[ProducerKey]
    next_cursor: str | None
    index_age_s: float | None


class ContextItemOut(BaseModel):
    """One line around the moment."""

    id: UUID
    kind: ItemKind
    start_s: float | None
    end_s: float | None
    text: str
    label: str | None
    speaker: str | None


class MediaOut(BaseModel):
    """What the preview plays or shows; ``url`` is None when only Open works."""

    kind: Literal["audio", "video", "image"]
    url: str | None


class ContextOut(BaseModel):
    """An asset around one time."""

    asset: AssetOut
    items: list[ContextItemOut] = Field(max_length=100)
    media: MediaOut | None
    open: str | None


class AskIn(BaseModel):
    """A question for the archive."""

    model_config = ConfigDict(hide_input_in_errors=True)

    q: str = Field(min_length=1, max_length=MAX_QUERY_CHARS)
    filters: SearchFilters = Field(default_factory=SearchFilters)


class AskCitations(BaseModel):
    """First event: the moments the answer may cite, numbered from 1 in this order."""

    event: ClassVar[str] = "citations"
    type: Literal["citations"] = "citations"
    moments: list[MomentOut]


class AskDelta(BaseModel):
    """A piece of the answer."""

    event: ClassVar[str] = "delta"
    type: Literal["delta"] = "delta"
    text: str


class AskDone(BaseModel):
    """The answer is complete; ``cited`` are the citation numbers it used."""

    event: ClassVar[str] = "done"
    type: Literal["done"] = "done"
    cited: list[int]


class AskFailed(BaseModel):
    """The answer cannot be written; the citations still stand."""

    event: ClassVar[str] = "error"
    type: Literal["error"] = "error"
    code: ErrorCode


AskEvent = AskCitations | AskDelta | AskDone | AskFailed


class CameraOut(BaseModel):
    """One camera and its newest picture.

    ``place`` is where the household says its cameras are, or empty. ``picture`` is this API's
    path of the full picture; None when there is none.
    """

    id: UUID
    name: str
    place: str
    picture_at: datetime | None
    picture: str | None


class CamerasOut(BaseModel):
    """Cameras now: empty unless the words are about cameras or the latest.

    ``events`` are the newest camera events; ``partial`` names a detector that did not answer.
    """

    cameras: list[CameraOut]
    events: list[MomentOut]
    partial: list[ProducerKey]


class SourceStatusOut(BaseModel):
    """The synchronisation of one account."""

    app: ProducerKey
    name: str
    account: str
    state: SourceState
    last_success_at: datetime | None
    last_attempt_at: datetime | None
    next_attempt_at: datetime | None
    asset_count: int
    item_count: int


class StatusOut(BaseModel):
    """The state of the index."""

    sources: list[SourceStatusOut]
