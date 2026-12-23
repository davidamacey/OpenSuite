"""OpenPapers, read through its suite feed (OpenPapers ``contracts/openapi.json``: operations
``list_suite_assets``, ``get_suite_asset``, ``get_suite_thumbnail`` and ``list_suite_deleted``).

One adapter for the household, with the feed token in the secret ``papers_token``
(``OPENSUITE_PAPERS_TOKEN_FILE``, principal ``opensuite``, scope ``suite:feed``); without the file
OpenPapers is not read. The feed lists only documents the whole family may see, so nothing private
to one person reaches the index. A document is one asset (``external_id`` is its id); each of its
passages is an item with the page it is on and where on that page.

The feed also lists the documents that were deleted or stopped being shared: those are named as
removed, so the delete guard does not hold them back. OpenPapers' own search is not asked: its
passages are already in the index.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Mapping
from typing import Literal
from urllib.parse import quote

import httpx
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError

from ..settings import PortalSettings, read_secret
from .base import ProducerShapeError
from .http import Bounds, ProducerHttp
from .models import (
    THUMBNAIL_MAX_BYTES,
    AppPath,
    AssetDoc,
    AssetLink,
    AssetRef,
    FoldedRef,
    GroupRef,
    ItemDoc,
    LiveHit,
    MediaLink,
    Origin,
    PersonDoc,
    ProducerKey,
    RemovedRef,
    Thumbnail,
    TrackDoc,
)
from .openaudio import CursorPage, cursor_pages

log = logging.getLogger(__name__)

PAGE_SIZE = 200  # the most the feed gives
_PictureType = Literal["image/jpeg", "image/png", "image/webp"]
_PICTURES: dict[str, _PictureType] = {
    "image/jpeg": "image/jpeg",
    "image/png": "image/png",
    "image/webp": "image/webp",
}


class _Wire(BaseModel):
    model_config = ConfigDict(extra="ignore", hide_input_in_errors=True)


class _Listed(_Wire):
    external_id: str = Field(min_length=1, max_length=200)
    kind: Literal["document"]
    fingerprint: str = Field(max_length=500)
    updated_at: AwareDatetime


class _AssetPage(CursorPage):
    items: list[_Listed]


class _Gone(_Wire):
    external_id: str = Field(min_length=1, max_length=200)


class _GonePage(CursorPage):
    items: list[_Gone]


class _Passage(_Wire):
    text: str = ""
    label: str | None = None
    page: int | None = None
    region: tuple[float, float, float, float] | None = None
    origin: Origin = "model"


class _Track(_Wire):
    kind: Literal["text", "table", "ocr", "email"]
    model: str = ""
    items: list[_Passage] = Field(default_factory=list)


class _Asset(_Wire):
    external_id: str = Field(min_length=1, max_length=200)
    kind: Literal["document"]
    title: str = ""
    captured_at: AwareDatetime | None = None
    link: dict[str, str] = Field(default_factory=dict)
    tracks: list[_Track] = Field(default_factory=list)


def _doc(asset: _Asset) -> AssetDoc:
    try:
        return AssetDoc(
            external_id=asset.external_id,
            kind="document",
            title=asset.title,
            captured_at=asset.captured_at,
            link={k: v for k, v in asset.link.items() if k == "page_path"},
            tracks=tuple(
                TrackDoc(
                    kind=track.kind,
                    model=track.model,
                    items=tuple(
                        ItemDoc(
                            text=passage.text,
                            label=passage.label,
                            page=passage.page,
                            region=passage.region,
                            origin=passage.origin,
                        )
                        for passage in track.items
                    ),
                )
                for track in asset.tracks
            ),
        )
    except ValidationError as exc:
        raise ProducerShapeError(f"document: {exc.error_count()} bad field(s)") from None


def _fingerprint(listed: _Listed) -> str:
    return f"{listed.fingerprint}@{listed.updated_at.isoformat()}"


class OpenPapersAdapter:
    """The one reader of OpenPapers' suite feed."""

    key: ProducerKey = "openpapers"
    account = "household"

    def __init__(
        self,
        settings: PortalSettings,
        token: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._http = ProducerHttp(
            str(settings.papers_url),
            Bounds(settings.papers_timeout_s, settings.papers_max_rps, settings.max_response_bytes),
            headers={"Authorization": f"Bearer {token}"},
            transport=transport,
        )

    async def enumerate(
        self, known_groups: Mapping[str, int]
    ) -> AsyncIterator[AssetRef | GroupRef | FoldedRef | RemovedRef]:
        """Every shared document, then every one the feed says is gone."""
        listed: set[str] = set()
        async for page in cursor_pages(
            self._http, "/v1/suite/assets", _AssetPage, params={"limit": PAGE_SIZE}
        ):
            for item in page.items:
                listed.add(item.external_id)
                yield AssetRef(
                    external_id=item.external_id, kind="document", fingerprint=_fingerprint(item)
                )
        async for gone_page in cursor_pages(
            self._http, "/v1/suite/deleted", _GonePage, params={"limit": PAGE_SIZE}
        ):
            for gone in gone_page.items:
                # A document shared again after it was unshared is in both lists: it stays.
                if gone.external_id not in listed:
                    yield RemovedRef(external_id=gone.external_id)

    async def fetch(self, ref: AssetRef) -> AssetDoc:
        """The document's title, date and passages."""
        asset = await self._http.get(
            "/v1/suite/assets/{asset_id}", _Asset, path={"asset_id": ref.external_id}
        )
        return _doc(asset)

    async def people(self) -> AsyncIterator[PersonDoc]:
        """None: a document's owner is not a person in the photos or recordings."""
        return
        yield

    async def live_search(self, q: str, limit: int) -> list[LiveHit] | None:
        """None: see the module's description."""
        return None

    async def thumbnail(self, external_id: str) -> Thumbnail:
        """A picture of the document's first page."""
        content, media_type = await self._http.get_bytes(
            "/v1/suite/assets/{asset_id}/thumbnail",
            path={"asset_id": external_id},
            max_bytes=THUMBNAIL_MAX_BYTES,
        )
        content_type = _PICTURES.get(media_type or "")
        if not content or content_type is None:
            raise ProducerShapeError("the thumbnail is not a picture")
        return Thumbnail(content=content, content_type=content_type)

    async def media(self, asset: AssetLink, t: float | None) -> MediaLink | None:
        """None: a document opens in OpenPapers' viewer, which needs the person's sign-in."""
        return None

    def open_link(self, asset: AssetLink, t: float | None) -> AppPath:
        """The document in OpenPapers' viewer; documents have no time to seek."""
        return AppPath(app_id=self.key, path=f"/d/{quote(asset.external_id, safe='')}")

    async def aclose(self) -> None:
        """Close the HTTP client."""
        await self._http.aclose()


def create_adapters(settings: PortalSettings) -> list[OpenPapersAdapter]:
    """One adapter for the household, or none while the feed token is not there."""
    token = read_secret("papers_token")
    if token is None:
        log.warning("openpapers is not read: secret papers_token is not set")
        return []
    return [OpenPapersAdapter(settings, token)]
