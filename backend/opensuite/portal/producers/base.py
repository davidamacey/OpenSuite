"""The contract of a producer adapter and the errors it may raise.

Each adapter module (see ``registry``) has ``create_adapters(settings) -> list[ProducerAdapter]``,
one adapter per account it reads with.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable, Mapping
from typing import Protocol, runtime_checkable
from uuid import UUID

from ..settings import PortalSettings
from .models import (
    AppPath,
    AssetDoc,
    AssetLink,
    AssetRef,
    CameraDoc,
    FoldedRef,
    GroupRef,
    LiveHit,
    MediaLink,
    PersonDoc,
    ProducerKey,
    RemovedRef,
    Thumbnail,
)


class ProducerError(Exception):
    """A producer did not give what was asked. Messages never carry content or credentials."""


class ProducerUnavailable(ProducerError):
    """No connection, a timeout or a server error: try again later."""


class ProducerRateLimited(ProducerError):
    """The producer asks to wait ``retry_after`` seconds."""

    def __init__(self, retry_after: float) -> None:
        super().__init__(retry_after)
        self.retry_after = retry_after


class ProducerAuthFailed(ProducerError):
    """The reader credential was refused. Retrying does not help."""


class ProducerShapeError(ProducerError):
    """The answer is not what the adapter knows: the producer's API changed."""


class ProducerNotFound(ProducerError):
    """The asset, or the thing asked about it, does not exist."""


class AssetSkipped(ProducerError):
    """The asset must be left as it is this pass (for example, a redaction is pending)."""


class ProducerAdapter(Protocol):
    """Reads one account of one producer."""

    key: ProducerKey
    account: str

    def enumerate(
        self, known_groups: Mapping[str, int]
    ) -> AsyncIterator[AssetRef | GroupRef | FoldedRef | RemovedRef]:
        """Every live asset.

        An adapter whose producer lists its removals also yields a :class:`RemovedRef` for each.

        An adapter whose enumeration has groups yields one :class:`GroupRef` per group, and may
        skip a group whose count equals the one in ``known_groups`` (empty for a full pass).
        Implemented as an async generator.
        """
        ...

    async def fetch(self, ref: AssetRef) -> AssetDoc:
        """The asset's fields, tracks and items.

        ``ref`` may come from the index (the rolling refresh), so this works from
        ``external_id`` and ``kind`` alone.
        """
        ...

    def people(self) -> AsyncIterator[PersonDoc]:
        """Every named person. Implemented as an async generator."""
        ...

    async def live_search(self, q: str, limit: int) -> list[LiveHit] | None:
        """The producer's own search, or None when it has none."""
        ...

    async def thumbnail(self, external_id: str) -> Thumbnail:
        """A small image, or :class:`ProducerNotFound`."""
        ...

    async def media(self, asset: AssetLink, t: float | None) -> MediaLink | None:
        """What plays or shows the asset in a browser at ``t``, or None."""
        ...

    def open_link(self, asset: AssetLink, t: float | None) -> AppPath:
        """Where the asset opens in its app, at ``t`` seconds when given."""
        ...

    async def aclose(self) -> None:
        """Close the HTTP client."""
        ...


@runtime_checkable
class CameraProducer(Protocol):
    """An adapter whose app has cameras, read live."""

    key: ProducerKey

    async def cameras(self) -> list[CameraDoc]:
        """Every camera with its newest picture's time."""
        ...

    async def camera_picture(self, camera: UUID, event: UUID | None) -> Thumbnail:
        """The picture in full: the poster of ``event``, else the camera's last live snapshot.

        Raises:
            ProducerNotFound: there is none.
        """
        ...


AdapterFactory = Callable[[PortalSettings], list[ProducerAdapter]]
