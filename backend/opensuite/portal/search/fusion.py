"""Reciprocal rank fusion of the candidate lists."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from ..index import AssetRow, Candidate
from ..producers.models import LiveHit
from ..schemas import ItemKind


@dataclass(frozen=True)
class Hit:
    """A matching place: an indexed item, or an answer of a producer's live search."""

    asset: AssetRow
    kind: ItemKind | None  # None: a live hit, which has no item
    start_s: float | None
    end_s: float | None
    item_id: int | None = None
    speaker: str | None = None
    person: str | None = None

    @property
    def identity(self) -> object:
        """What makes two entries of the lists the same hit."""
        if self.item_id is not None:
            return self.item_id
        return (self.asset.id, self.start_s, self.end_s)

    @classmethod
    def indexed(cls, found: Candidate) -> Hit:
        """The hit of an index candidate."""
        return cls(
            found.asset,
            found.kind,
            found.start_s,
            found.end_s,
            found.item_id,
            found.speaker,
            found.person,
        )

    @classmethod
    def live(cls, asset: AssetRow, found: LiveHit) -> Hit:
        """The hit of a producer's answer; a lone start or end is a single instant."""
        start = found.start_s if found.start_s is not None else found.end_s
        end = start if found.end_s is None or start is None else max(start, found.end_s)
        return cls(asset, None, start, end)


@dataclass(frozen=True)
class Fused:
    """A hit and its fused score. ``lexical``: the words of the search are in it."""

    hit: Hit
    score: float
    lexical: bool


def fuse(lexical: Sequence[Hit], *others: Sequence[Hit], k: int) -> list[Fused]:
    """``score = sum(1 / (k + rank))`` over the lists, ranks counted from 1."""
    scores: dict[object, float] = {}
    hits: dict[object, Hit] = {}
    for ranked in (lexical, *others):
        for rank, hit in enumerate(ranked, start=1):
            scores[hit.identity] = scores.get(hit.identity, 0.0) + 1 / (k + rank)
            hits.setdefault(hit.identity, hit)
    with_words = {hit.identity for hit in lexical}
    return [Fused(hit, scores[key], key in with_words) for key, hit in hits.items()]
