"""Which listed assets must be fetched."""

from __future__ import annotations

from opensuite.portal.producers.models import AssetRef
from opensuite.portal.sync.planner import plan_page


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
