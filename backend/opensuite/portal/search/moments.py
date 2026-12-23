"""Hits of one asset that are close in time become one moment."""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from ..index import AssetRow
from ..index.reader import CHIPS
from ..schemas import FacetOut, FacetsOut, Reason, SearchKind
from .fusion import Fused, Hit

REST_WEIGHT = 0.25
BEST_CAP = 2
FACET_VALUES = 20
_SOUNDS = ("audio", "recording")


def _reason(hit: Hit) -> Reason:
    sounds = hit.asset.kind in _SOUNDS
    match hit.kind:
        case None | "caption":
            return "sound" if sounds else "object"
        case "transcript":
            return "said"
        case "event" | "emotion":
            return "sound"
        case "ocr":
            return "text"
        case "text" | "table" | "email":
            return "doc"
        case other:
            return other


def _chips(hit: Hit) -> list[SearchKind]:
    """The facet chips a hit belongs to: the same meaning as the search's ``kind`` filter."""
    if hit.kind is None:
        return [c for c, (_, assets) in CHIPS.items() if assets and hit.asset.kind in assets]
    return [
        chip
        for chip, (items, assets) in CHIPS.items()
        if (items is None or hit.kind in items) and (assets is None or hit.asset.kind in assets)
    ]


def sort_key(score: float, captured: float | None, key: str) -> tuple[float, float, str]:
    """Score, then newest (undated last), then key."""
    return (-score, math.inf if captured is None else -captured, key)


@dataclass(frozen=True)
class Moment:
    """A place in an asset that matched; ``hits`` are best first."""

    asset: AssetRow
    start_s: float
    end_s: float
    score: float
    timed: bool
    hits: tuple[Hit, ...]
    snippet_item: int | None

    @property
    def key(self) -> str:
        """``<asset public id>@<start ms>-<end ms>``."""
        return f"{self.asset.public_id}@{round(self.start_s * 1000)}-{round(self.end_s * 1000)}"

    @property
    def captured(self) -> float | None:
        """The asset's time as a number."""
        return self.asset.captured_at.timestamp() if self.asset.captured_at else None

    @property
    def order(self) -> tuple[float, float, str]:
        """Where the moment stands among all of them."""
        return sort_key(self.score, self.captured, self.key)

    @property
    def reasons(self) -> list[Reason]:
        """Why it matched, best hit first, each once."""
        return list(dict.fromkeys(_reason(hit) for hit in self.hits))

    @property
    def chips(self) -> set[SearchKind]:
        """The facet chips it belongs to."""
        return {chip for hit in self.hits for chip in _chips(hit)}

    @property
    def speaker(self) -> str | None:
        """The speaker of the best hit that has one."""
        return next((hit.speaker for hit in self.hits if hit.speaker), None)

    @property
    def person(self) -> str | None:
        """The person of the best hit that has one."""
        return next((hit.person for hit in self.hits if hit.person), None)


def _score(found: Sequence[Fused]) -> float:
    scores = sorted((f.score for f in found), reverse=True)
    return min(scores[0] + REST_WEIGHT * sum(scores[1:]), BEST_CAP * scores[0])


def _groups(timed: Iterable[Fused], gap_s: float) -> list[list[Fused]]:
    groups: list[list[Fused]] = []
    end = 0.0
    for found in sorted(timed, key=lambda f: (f.hit.start_s or 0.0, f.hit.end_s or 0.0)):
        start, stop = found.hit.start_s or 0.0, found.hit.end_s or 0.0
        if groups and start - end <= gap_s:
            groups[-1].append(found)
            end = max(end, stop)
        else:
            groups.append([found])
            end = stop
    return groups


def _moment(found: Sequence[Fused]) -> Moment:
    ranked = sorted(found, key=lambda f: (-f.score, f.hit.start_s or 0.0))
    timed = [f.hit for f in ranked if f.hit.start_s is not None]
    items = [f for f in ranked if f.hit.item_id is not None]
    worded = next((f for f in items if f.lexical), items[0] if items else None)
    return Moment(
        asset=ranked[0].hit.asset,
        start_s=min((h.start_s or 0.0 for h in timed), default=0.0),
        end_s=max((h.end_s or 0.0 for h in timed), default=0.0),
        score=_score(ranked),
        timed=bool(timed),
        hits=tuple(f.hit for f in ranked),
        snippet_item=worded.hit.item_id if worded else None,
    )


def _asset_moments(found: Sequence[Fused], gap_s: float) -> list[Moment]:
    groups = _groups((f for f in found if f.hit.start_s is not None), gap_s)
    untimed = [f for f in found if f.hit.start_s is None]
    if untimed:
        if groups:
            # Hits without a time (title, summary, a whole photo) strengthen the best moment.
            max(groups, key=_score).extend(untimed)
        else:
            groups = [untimed]
    return [_moment(group) for group in groups]


def build(found: Iterable[Fused], *, gap_s: float) -> list[Moment]:
    """The moments of the fused hits, in the order they are shown."""
    by_asset: dict[int, list[Fused]] = {}
    for item in found:
        by_asset.setdefault(item.hit.asset.id, []).append(item)
    moments = [m for hits in by_asset.values() for m in _asset_moments(hits, gap_s)]
    return sorted(moments, key=lambda m: m.order)


def _facet(values: Iterable[str]) -> list[FacetOut]:
    ranked = sorted(Counter(values).items(), key=lambda pair: (-pair[1], pair[0]))
    return [FacetOut(value=value, count=count) for value, count in ranked[:FACET_VALUES]]


def facets(moments: Sequence[Moment]) -> FacetsOut:
    """How many of the top results have each value."""
    return FacetsOut(
        kind=_facet(chip for m in moments for chip in m.chips),
        app=_facet(m.asset.producer for m in moments),
        year=_facet(str(m.asset.captured_at.year) for m in moments if m.asset.captured_at),
        # Only speakers: the chip narrows with the speaker filter, which a face's name never meets.
        speaker=_facet(name for m in moments for name in {h.speaker for h in m.hits} if name),
    )
