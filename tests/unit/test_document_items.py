"""A passage of a document carries its page and where on it; older items hash as before."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from opensuite.portal.index.writer import _item_content, _item_row
from opensuite.portal.producers.models import ItemDoc


def test_a_passage_keeps_its_page_and_region_in_its_row() -> None:
    passage = ItemDoc(text="Bleed the radiator.", page=3, region=(0.1, 0.2, 0.9, 0.25))

    row = _item_row("text", passage, None)

    assert (row["page"], row["region"]) == (3, [0.1, 0.2, 0.9, 0.25])


@pytest.mark.parametrize(
    "place",
    [
        {"region": (0.1, 0.2, 0.9, 0.3)},  # a region needs its page
        {"page": 0},
        {"page": 1, "region": (0.1, 0.2, 1.2, 0.3)},
        {"page": 1, "region": (0.5, 0.2, 0.4, 0.3)},  # right of left
    ],
)
def test_a_place_that_cannot_be_on_a_page_is_refused(place: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        ItemDoc.model_validate({"text": "x", **place})


def test_an_item_without_a_place_hashes_as_before_documents_existed() -> None:
    said = ItemDoc(text="hello", start_s=1.0, end_s=2.0, speaker="Ann")

    assert _item_content(said) == {
        "start_s": 1.0,
        "end_s": 2.0,
        "text": "hello",
        "label": None,
        "speaker": "Ann",
        "person_external_id": None,
        "confidence": None,
        "origin": "model",
    }
    assert _item_content(ItemDoc(text="p", page=2))["page"] == 2
