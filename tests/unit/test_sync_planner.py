"""Which listed assets must be fetched, and when deleting the unlisted ones is held back."""

from __future__ import annotations

import pytest

from opensuite.portal.producers.models import AssetRef
from opensuite.portal.sync.planner import plan_page, trips_delete_guard


def ref(external_id: str, fingerprint: str = "1") -> AssetRef:
    return AssetRef(external_id=external_id, kind="audio", fingerprint=fingerprint)


def ids(refs: tuple[AssetRef, ...]) -> list[str]:
    return [r.external_id for r in refs]


def test_each_ref_is_sorted_by_its_stored_fingerprint() -> None:
    plan = plan_page(
        [ref("added"), ref("edited", "2"), ref("same", "1")], {"edited": "1", "same": "1"}
    )

    assert ids(plan.new) == ["added"]
    assert ids(plan.changed) == ["edited"]
    assert ids(plan.unchanged) == ["same"]


def test_an_asset_listed_twice_on_a_page_is_planned_once() -> None:
    plan = plan_page([ref("a"), ref("b"), ref("a")], {})

    assert ids(plan.new) == ["a", "b"]


def test_an_empty_stored_fingerprint_is_still_known() -> None:
    plan = plan_page([ref("a", "")], {"a": ""})

    assert ids(plan.unchanged) == ["a"]
    assert plan.new == ()


def test_stored_assets_that_are_not_listed_are_not_planned() -> None:
    plan = plan_page([], {"gone": "1"})

    assert plan.new == plan.changed == plan.unchanged == ()


@pytest.mark.parametrize(
    ("doomed", "total", "stops"),
    [
        (1, 4, False),  # past the fraction, under the floor: a small source deletes normally
        (100, 100, True),  # a producer that suddenly lists nothing
        (3, 4, False),  # exactly the floor
        (4, 4, True),  # one past the floor
        (20, 100, False),  # exactly the fraction
        (21, 100, True),  # one past the fraction
        (0, 0, False),
    ],
)
def test_deleting_is_held_back_only_past_both_limits(doomed: int, total: int, stops: bool) -> None:
    assert trips_delete_guard(doomed, total, max_fraction=0.2, floor=3) is stops
