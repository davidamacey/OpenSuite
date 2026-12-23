"""What every adapter returns: the Media Index shapes, whatever the producer's own API looks like.

The asset's title is a field here; the index writer turns it into the ``title`` item, so adapters
emit no title track.
"""

from __future__ import annotations

from typing import Literal, Self
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

ProducerKey = Literal["opentranscribe", "openaudio", "openprocessor", "ring-detector", "openpapers"]
AssetKind = Literal["recording", "audio", "photo", "video", "document"]
TrackKind = Literal[
    "transcript",
    "summary",
    "event",
    "emotion",
    "label",
    "caption",
    "ocr",
    "object",
    "face",
    "text",
    "table",
    "email",
]
MAX_PAGE = 32_767  # item.page is a smallint
Origin = Literal["model", "edited", "human"]
THUMBNAIL_MAX_BYTES = 2 * 1024 * 1024


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)


class AssetRef(_Model):
    """One live asset as an enumeration lists it.

    ``fingerprint`` changes when the listing shows a change. ``group`` is the part of the
    enumeration the asset belongs to (an OpenProcessor timeline bucket), empty when there is none.
    """

    external_id: str = Field(min_length=1, max_length=200)
    kind: AssetKind
    fingerprint: str = Field(max_length=1000)
    group: str = ""


class GroupRef(_Model):
    """One enumeration group and its size.

    ``skipped`` says the count matched the known one and the group's assets were not listed: they
    are unchanged and must not be treated as deleted.
    """

    name: str = Field(min_length=1, max_length=200)
    count: int = Field(ge=0)
    skipped: bool = False


class FoldedRef(_Model):
    """A record that is not an asset of its own: the assets named in ``into`` say all of it.

    Its stored asset, if any, goes once those are saved, and is not counted as a lost one.
    """

    external_id: str = Field(min_length=1, max_length=200)
    into: tuple[str, ...] = Field(min_length=1)


class RemovedRef(_Model):
    """A record the producer says it removed, or no longer lets out.

    Its stored asset goes with the other unlisted ones, and is not counted as a lost one: the
    delete guard is against a listing that is wrong, not against what the producer names.
    """

    external_id: str = Field(min_length=1, max_length=200)


class ItemDoc(_Model):
    """One searchable thing in an asset. Untimed items have neither start nor end.

    A passage of a document has its ``page`` (from 1) and may have its ``region`` on that page:
    left, top, right, bottom, each from 0 to 1.
    """

    start_s: float | None = Field(default=None, ge=0)
    end_s: float | None = Field(default=None, ge=0)
    text: str = ""
    label: str | None = None
    speaker: str | None = None
    person_external_id: str | None = None
    confidence: float | None = None
    origin: Origin = "model"
    page: int | None = Field(default=None, ge=1, le=MAX_PAGE)
    region: tuple[float, float, float, float] | None = None

    @model_validator(mode="after")
    def _check_place(self) -> Self:
        if self.region is None:
            return self
        if self.page is None:
            raise ValueError("a region needs its page")
        left, top, right, bottom = self.region
        if not all(0 <= value <= 1 for value in self.region):
            raise ValueError("region values are from 0 to 1")
        if right < left or bottom < top:
            raise ValueError("region ends before it starts")
        return self

    @model_validator(mode="after")
    def _check_times(self) -> Self:
        if (self.start_s is None) != (self.end_s is None):
            raise ValueError("start_s and end_s are given together or not at all")
        if self.start_s is not None and self.end_s is not None and self.end_s < self.start_s:
            raise ValueError("end_s is before start_s")
        return self


class TrackDoc(_Model):
    """The items of one kind from one model."""

    kind: TrackKind
    model: str = ""
    items: tuple[ItemDoc, ...] = ()


class AssetDoc(_Model):
    """Everything about one asset. ``link`` holds what the adapter needs to link to it later."""

    external_id: str = Field(min_length=1, max_length=200)
    kind: AssetKind
    title: str = ""
    duration_s: float | None = Field(default=None, ge=0)
    captured_at: AwareDatetime | None = None
    link: dict[str, str] = Field(default_factory=dict)
    tracks: tuple[TrackDoc, ...] = ()

    @model_validator(mode="after")
    def _one_track_per_kind_and_model(self) -> Self:
        keys = [(track.kind, track.model) for track in self.tracks]
        if len(set(keys)) != len(keys):
            raise ValueError("two tracks have the same kind and model")
        return self


class PersonDoc(_Model):
    """A named person of a producer."""

    external_id: str = Field(min_length=1, max_length=200)
    name: str = Field(min_length=1, max_length=200)


class LiveHit(_Model):
    """One answer of a producer's own search; the list's order is its rank."""

    external_id: str = Field(min_length=1, max_length=200)
    start_s: float | None = Field(default=None, ge=0)
    end_s: float | None = Field(default=None, ge=0)
    score: float = 0.0


class Thumbnail(_Model):
    """A small image."""

    content: bytes = Field(max_length=THUMBNAIL_MAX_BYTES)
    content_type: Literal["image/jpeg", "image/png", "image/webp"]


class AssetLink(_Model):
    """A stored asset, as much of it as an adapter needs to link to it."""

    external_id: str
    kind: AssetKind
    link: dict[str, str] = Field(default_factory=dict)


class AppPath(_Model):
    """A path inside an app; host, scheme and port come from the app list and the visitor."""

    app_id: ProducerKey
    path: str = Field(pattern=r"^/([^/\s]\S*)?$")  # never protocol-relative


class MediaLink(_Model):
    """Something a browser can play or show for an asset."""

    kind: Literal["audio", "video", "image"]
    url: AppPath


class CameraDoc(_Model):
    """One camera and its newest picture: a clip's poster (``picture_event``), else the last
    live snapshot. ``picture_at`` None: there is no picture of it.
    """

    id: UUID
    name: str = Field(max_length=100)
    picture_at: AwareDatetime | None = None
    picture_event: UUID | None = None
