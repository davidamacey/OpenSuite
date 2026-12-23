"""Which questions ask for the newest, and what they ask it of."""

from __future__ import annotations

import pytest

from opensuite.portal.ask.recency import asks_for_newest, asks_for_pictures, subject


@pytest.mark.parametrize(
    "q",
    [
        "What is the latest picture of the cabin?",
        "Who came by last?",
        "the most recent call with Ann",
        "newest photo",
        "What happened today?",
        "Did the dog bark yesterday",
        "anything this week",
        "Who is at the door right now?",
        "recently seen vehicles",
    ],
)
def test_a_question_about_the_latest_is_seen(q: str) -> None:
    assert asks_for_newest(q)


@pytest.mark.parametrize(
    "q", ["Who boiled the kettle?", "What lasts longer?", "snowy weather at the cabin"]
)
def test_other_questions_are_not(q: str) -> None:
    assert not asks_for_newest(q)


@pytest.mark.parametrize(
    ("q", "words"),
    [
        ("What is the latest picture of the cabin?", "What is the of the cabin?"),
        ("most recent call with Ann", "call with Ann"),
        ("What happened yesterday?", "What ?"),
        ("newest photos", ""),
    ],
)
def test_the_words_about_time_and_pictures_are_not_what_is_looked_for(q: str, words: str) -> None:
    assert subject(q) == words


def test_a_picture_is_asked_for_by_name() -> None:
    assert asks_for_pictures("latest snapshot of the porch")
    assert not asks_for_pictures("latest call")
