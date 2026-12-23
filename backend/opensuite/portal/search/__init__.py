"""Search: candidates from the index and the producers, fused into moments.

``service`` implements :class:`SearchService` and :class:`LibraryService`. Both raise
``PortalError`` (``cursor_invalid``, ``not_found``, ``index_unavailable``) and return wire models.
``host`` is the visitor's host name, for Open links.
"""

from __future__ import annotations

from typing import Protocol
from uuid import UUID

from ..producers.models import Thumbnail
from ..schemas import ContextOut, SearchOut, SearchParams, StatusOut


class SearchService(Protocol):
    """Moments that match."""

    async def search(self, params: SearchParams, *, host: str) -> SearchOut:
        """One page."""
        ...


class LibraryService(Protocol):
    """One asset, and the state of the index."""

    async def context(self, asset: UUID, *, t: float, span_s: float, host: str) -> ContextOut:
        """The asset around ``t``."""
        ...

    async def thumbnail(self, asset: UUID) -> Thumbnail:
        """The asset's picture."""
        ...

    async def status(self) -> StatusOut:
        """Every source's state."""
        ...
