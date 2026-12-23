"""The repository layer: all SQL of the portal lives in this package.

``writer`` implements :class:`IndexWriter` (used by ``sync`` and ``embed``), ``reader``
implements :class:`IndexReader` (used by ``search`` and ``ask``). Integer keys stay between the
repository and the services; only ``public_id`` goes out.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Protocol
from uuid import UUID

from ..producers.models import AssetDoc, AssetKind, AssetRef, PersonDoc, ProducerKey
from ..schemas import ItemKind, SearchFilters

SyncErrorCode = Literal[
    "unavailable", "rate_limited", "auth_failed", "shape", "delete_guard", "internal"
]


class DeleteGuardError(Exception):
    """A pass would delete too large a share of a source; nothing was deleted."""


@dataclass(frozen=True)
class SourceCursor:
    """Where a source's synchronisation stands."""

    source_id: int
    last_full_at: datetime | None
    groups: Mapping[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class PassResult:
    """How one pass ended. ``error_code`` None means it succeeded."""

    started_at: datetime
    seen: int = 0
    changed: int = 0
    deleted: int = 0
    full: bool = False
    groups: Mapping[str, int] = field(default_factory=dict)
    error_code: SyncErrorCode | None = None
    retry_after_s: float | None = None


@dataclass(frozen=True)
class PendingText:
    """An item that has no current vector."""

    item_id: int
    text: str


class IndexWriter(Protocol):
    """What synchronisation and embedding write."""

    async def ensure_source(self, producer: ProducerKey, account: str) -> SourceCursor:
        """The source's row, created when it is new."""
        ...

    async def take_lease(self, source_id: int, owner: str, ttl_s: int) -> bool:
        """Claim the source; False when another has it or it is backing off."""
        ...

    async def finish_pass(
        self, source_id: int, owner: str, result: PassResult, *, backoff_cap_s: float
    ) -> None:
        """Record the run, set the failures and next attempt, release the lease."""
        ...

    async def upsert_people(self, source_id: int, people: Sequence[PersonDoc]) -> int:
        """Store people; a renamed person's items are relabelled and re-embedded."""
        ...

    async def fingerprints(self, source_id: int, external_ids: Sequence[str]) -> dict[str, str]:
        """The stored fingerprint of each of these assets that is known."""
        ...

    async def save_asset(self, source_id: int, ref: AssetRef, doc: AssetDoc) -> None:
        """One transaction: the asset, its title item and every track that changed."""
        ...

    async def stalest(self, source_id: int, limit: int) -> list[AssetRef]:
        """The assets fetched longest ago, as references built from their rows."""
        ...

    async def delete_unseen(
        self,
        source_id: int,
        *,
        seen: Collection[str],
        skipped_groups: Collection[str],
        max_fraction: float,
        accounted: Collection[str] = (),
    ) -> int:
        """Delete what a complete enumeration did not list.

        ``accounted``: those of them whose going is known (they are now part of another asset, or
        the producer says it removed them); the guard passes them over.

        Raises:
            DeleteGuardError: that would be more than ``max_fraction`` of the source's assets.
        """
        ...

    async def pending_embeddings(self, limit: int) -> list[PendingText]:
        """Items that need a vector."""
        ...

    async def save_embeddings(
        self, *, model: str, revision: str, dim: int, vectors: Sequence[tuple[int, list[float]]]
    ) -> None:
        """Store vectors by item key and clear their marks."""
        ...

    async def prune_runs(self, older_than_days: int) -> int:
        """Delete old run records."""
        ...


@dataclass(frozen=True)
class AssetRow:
    """A stored asset."""

    id: int
    public_id: UUID
    producer: ProducerKey
    account: str
    external_id: str
    kind: AssetKind
    title: str
    duration_s: float | None
    captured_at: datetime | None
    link: Mapping[str, str]


@dataclass(frozen=True)
class Candidate:
    """A matching item; a list's order is its rank."""

    item_id: int
    asset: AssetRow
    kind: ItemKind
    start_s: float | None
    end_s: float | None
    speaker: str | None
    person: str | None


@dataclass(frozen=True)
class Snippet:
    """A short text with the matched character ranges."""

    text: str
    marks: tuple[tuple[int, int], ...] = ()


@dataclass(frozen=True)
class Window:
    """A time range of one asset."""

    asset_id: int
    start_s: float
    end_s: float


@dataclass(frozen=True)
class ItemRow:
    """A stored item."""

    public_id: UUID
    kind: ItemKind
    start_s: float | None
    end_s: float | None
    text: str
    label: str | None
    speaker: str | None


@dataclass(frozen=True)
class SourceRow:
    """A source and its state."""

    producer: ProducerKey
    name: str
    account: str
    last_success_at: datetime | None
    last_attempt_at: datetime | None
    next_attempt_at: datetime | None
    failures: int
    last_error_code: SyncErrorCode | None
    asset_count: int
    item_count: int


class IndexReader(Protocol):
    """What search, preview, status and questions read. Sets in, sets out."""

    async def lexical(self, q: str, filters: SearchFilters, limit: int) -> list[Candidate]:
        """Full-text matches, best first."""
        ...

    async def nearest(
        self, vector: Sequence[float], filters: SearchFilters, limit: int
    ) -> list[Candidate]:
        """The items whose vectors are closest, closest first."""
        ...

    async def newest(self, words: str, filters: SearchFilters, limit: int) -> list[Candidate]:
        """One item of each of the newest assets that hold one of ``words``, newest first.

        No words: the newest assets.
        """
        ...

    async def by_external_ids(
        self, producer: ProducerKey, external_ids: Sequence[str], filters: SearchFilters
    ) -> dict[str, AssetRow]:
        """The stored assets behind a producer's live hits."""
        ...

    async def snippets(self, q: str, item_ids: Sequence[int]) -> dict[int, Snippet]:
        """Snippets of the items of one page."""
        ...

    async def context(self, windows: Sequence[Window]) -> list[list[ItemRow]]:
        """The items of each window, in one query."""
        ...

    async def asset(self, public_id: UUID) -> AssetRow | None:
        """One asset by its public id."""
        ...

    async def items_around(
        self, asset_id: int, *, t: float, span_s: float, limit: int
    ) -> list[ItemRow]:
        """Items near ``t``, in time order."""
        ...

    async def sources(self) -> list[SourceRow]:
        """Every source."""
        ...
