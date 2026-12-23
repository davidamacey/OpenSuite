"""Cameras now: each camera's newest picture and the newest events, beside a question about them.

The list and the pictures are read from the detector when asked (GETs only); the events are the
indexed ones, so they are moments like any other.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence
from uuid import UUID

from .ask.recency import shows_cameras
from .errors import PortalError
from .producers.base import CameraProducer, ProducerAdapter, ProducerError, ProducerNotFound
from .producers.models import CameraDoc, ProducerKey, Thumbnail
from .schemas import CameraOut, CamerasOut, SearchFilters
from .search.service import Search
from .settings import PortalSettings

log = logging.getLogger(__name__)

CAMERAS_DEADLINE_S = 3.0
RECENT_EVENTS = 5
# The ring detector's identifiers of camera events; its visits are assets too.
_EVENTS = "event:"


async def live_cameras(
    adapters: Sequence[ProducerAdapter],
) -> tuple[list[CameraDoc], list[ProducerKey]]:
    """Every camera as its detector sees it now, and the producers that did not answer."""
    found: list[CameraDoc] = []
    failed: list[ProducerKey] = []
    for adapter in adapters:
        if not isinstance(adapter, CameraProducer):
            continue
        try:
            async with asyncio.timeout(CAMERAS_DEADLINE_S):
                found.extend(await adapter.cameras())
        except (ProducerError, TimeoutError, ValueError) as error:
            log.warning("cameras of %s: %s", adapter.key, type(error).__name__)
            failed.append(adapter.key)
    return found, failed


def _camera(camera: CameraDoc, place: str) -> CameraOut:
    picture = None
    if camera.picture_at:
        picture = f"/v1/cameras/{camera.id}/picture"
        if camera.picture_event:
            picture += f"?event={camera.picture_event}"
    return CameraOut(
        id=camera.id,
        name=camera.name,
        place=place,
        picture_at=camera.picture_at,
        picture=picture,
    )


class Cameras:
    """:class:`CameraService`, built for one request."""

    def __init__(self, search: Search, settings: PortalSettings) -> None:
        self._search = search
        self._settings = settings

    async def overview(self, q: str, app: ProducerKey | None, *, host: str) -> CamerasOut:
        """What to show beside ``q``: nothing unless it is about the cameras or the latest."""
        q = q.replace("\0", "")
        if not shows_cameras(q, app):
            return CamerasOut(cameras=[], events=[], partial=[])
        cameras, partial = await live_cameras(self._search.apps.adapters)
        recent = await self._search.newest(
            "", SearchFilters(app="ring-detector"), RECENT_EVENTS, external_prefix=_EVENTS
        )
        place = self._settings.ring_place.strip()
        return CamerasOut(
            cameras=[_camera(camera, place) for camera in cameras],
            events=await self._search.describe(q, recent, host),
            partial=partial,
        )

    async def picture(self, camera: UUID, event: UUID | None) -> Thumbnail:
        """The camera's picture: the poster of ``event``, or else its last live snapshot.

        Raises:
            PortalError: 404 when there is none, 503 when the detector does not answer.
        """
        missing = PortalError(404, "not_found", "There is no picture of that camera.")
        for adapter in self._search.apps.adapters:
            if not isinstance(adapter, CameraProducer):
                continue
            try:
                return await adapter.camera_picture(camera, event)
            except ProducerNotFound:
                raise missing from None
            except ProducerError as error:
                log.warning("camera picture of %s: %s", adapter.key, type(error).__name__)
                raise PortalError(
                    503,
                    "index_unavailable",
                    "The app with that picture did not answer.",
                    retry_after=30,
                ) from None
        raise missing
