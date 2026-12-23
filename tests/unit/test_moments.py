"""Hits become moments: merging, scores, reasons, order and facets."""

from __future__ import annotations

from datetime import UTC, datetime

from test_fusion import asset, hit

from opensuite.portal.schemas import FacetOut
from opensuite.portal.search.fusion import Fused, Hit
from opensuite.portal.search.moments import build, facets


def fused(item: Hit, score: float, *, lexical: bool = False) -> Fused:
    return Fused(item, score, lexical)


def test_neighbours_within_the_gap_are_one_moment() -> None:
    owner = asset()
    hits = [fused(hit(1, owner, 10), 0.3), fused(hit(2, owner, 17), 0.2)]
    hits.append(fused(hit(3, owner, 24.5), 0.1))

    moments = build(hits, gap_s=5)

    assert [(m.start_s, m.end_s) for m in moments] == [(10, 19), (24.5, 26.5)]


def test_a_moment_scores_its_best_hit_and_a_quarter_of_the_rest() -> None:
    owner = asset()

    [moment] = build([fused(hit(1, owner, 0), 0.4), fused(hit(2, owner, 1), 0.2)], gap_s=5)

    assert moment.score == 0.4 + 0.25 * 0.2


def test_many_hits_never_more_than_double_the_best_one() -> None:
    owner = asset()

    [moment] = build([fused(hit(n, owner, n), 0.1) for n in range(20)], gap_s=5)

    assert moment.score == 0.2


def test_an_untimed_hit_joins_the_best_moment_of_its_asset() -> None:
    owner = asset()
    hits = [fused(hit(1, owner, 0), 0.1), fused(hit(2, owner, 300), 0.3)]
    title = Hit(asset=owner, kind="title", start_s=None, end_s=None, item_id=3)

    moments = build([*hits, fused(title, 0.2)], gap_s=5)

    assert [(m.start_s, m.reasons) for m in moments] == [(300, ["said", "title"]), (0, ["said"])]


def test_an_asset_with_only_untimed_hits_has_one_moment_at_the_start() -> None:
    photo = asset(producer="openprocessor", kind="photo")
    face = Hit(asset=photo, kind="face", start_s=None, end_s=None, item_id=1, person="Ann")
    text = Hit(asset=photo, kind="ocr", start_s=None, end_s=None, item_id=2)

    [moment] = build([fused(face, 0.2), fused(text, 0.1)], gap_s=5)

    assert (moment.start_s, moment.end_s, moment.timed) == (0, 0, False)
    assert (moment.reasons, moment.person) == (["face", "text"], "Ann")
    assert moment.key == f"{photo.public_id}@0-0"


def test_the_snippet_comes_from_the_best_hit_that_has_the_words() -> None:
    owner = asset()
    hits = [fused(hit(1, owner, 0), 0.5), fused(hit(2, owner, 1), 0.1, lexical=True)]

    [moment] = build(hits, gap_s=5)

    assert moment.snippet_item == 2


def test_order_is_score_then_newest_then_key() -> None:
    old = asset(1, captured_at=datetime(2020, 1, 1, tzinfo=UTC))
    new = asset(2, captured_at=datetime(2025, 1, 1, tzinfo=UTC))
    undated = asset(3, captured_at=None)
    best = asset(4, captured_at=None)
    twin = asset(5, captured_at=datetime(2025, 1, 1, tzinfo=UTC))
    hits = [fused(hit(n, owner), 0.1) for n, owner in enumerate((undated, old, twin, new), 1)]

    moments = build([*hits, fused(hit(9, best), 0.2)], gap_s=5)

    assert [m.asset.id for m in moments] == [4, 2, 5, 1, 3]


def test_facets_count_the_moments_that_have_each_value() -> None:
    talk = asset(1)
    photo = asset(2, producer="openprocessor", kind="photo", captured_at=None)
    said = Hit(asset=talk, kind="transcript", start_s=0.0, end_s=1.0, item_id=1, speaker="Ann")
    later = Hit(asset=talk, kind="transcript", start_s=60.0, end_s=61.0, item_id=2, speaker="Ann")
    face = Hit(asset=photo, kind="face", start_s=None, end_s=None, item_id=3, person="Bo")

    found = facets(build([fused(said, 0.3), fused(later, 0.2), fused(face, 0.1)], gap_s=5))

    def counts(values: list[FacetOut]) -> dict[str, int]:
        return {f.value: f.count for f in values}

    assert counts(found.kind) == {"said": 2, "face": 1, "photo": 1}
    assert counts(found.app) == {"opentranscribe": 2, "openprocessor": 1}
    assert counts(found.year) == {"2026": 2}
    # A face's person is not a speaker: the speaker filter would find nothing for that name.
    assert counts(found.speaker) == {"Ann": 2}


def test_a_passage_of_a_document_is_a_document_reason_and_chip() -> None:
    paper = asset(producer="openpapers", kind="document")
    passage = Hit(asset=paper, kind="text", start_s=None, end_s=None, item_id=1)
    table = Hit(asset=paper, kind="table", start_s=None, end_s=None, item_id=2)
    scan = Hit(asset=paper, kind="ocr", start_s=None, end_s=None, item_id=3)

    [moment] = build([fused(passage, 0.3), fused(table, 0.2), fused(scan, 0.1)], gap_s=5)

    assert moment.reasons == ["doc", "text"]
    assert moment.chips == {"doc", "text"}
