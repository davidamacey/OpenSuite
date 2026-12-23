"""Text embeddings on the CPU. ``fastembed_embedder`` implements :class:`Embedder`."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pkgutil import resolve_name
from typing import Protocol

from ..settings import PortalSettings

EMBEDDER_FACTORY = "opensuite.portal.embed.fastembed_embedder:create_embedder"


class Embedder(Protocol):
    """A loaded model. Both methods work off the event loop."""

    model_name: str
    revision: str
    dim: int

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        """One vector per text, in order."""
        ...

    async def embed_query(self, text: str) -> list[float]:
        """The vector of a search, with the model's query prefix."""
        ...


def load_embedder(settings: PortalSettings) -> Embedder:
    """Load the model from the local weights; blocks, so call it off the event loop."""
    factory: Callable[[PortalSettings], Embedder] = resolve_name(EMBEDDER_FACTORY)
    return factory(settings)
