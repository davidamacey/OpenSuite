"""A snippet never stops inside a word or a time."""

from __future__ import annotations

from collections.abc import Sequence
from types import SimpleNamespace
from typing import Any

from opensuite.portal.index.reader import (
    MARK_START,
    MARK_STOP,
    SqlIndexReader,
)

SAID = (
    "Housekeeper was there, seen by the Side camera: arrived Monday 14 September 2026 at 11:05, "
    "left Monday 14 September 2026 at 13:40."
)


class Stored(SqlIndexReader):
    """Answers the headline query with what PostgreSQL would."""

    def __init__(self, body: str, headline: str) -> None:
        self._row = SimpleNamespace(id=1, body=body, headline=headline)

    async def _rows(self, statement: Any) -> Sequence[Any]:
        return [self._row]


def marked(fragment: str, word: str) -> str:
    return fragment.replace(word, f"{MARK_START}{word}{MARK_STOP}", 1)


async def snippet(body: str, headline: str) -> tuple[str, list[str]]:
    found = (await Stored(body, headline).snippets("q", [1]))[1]
    return found.text, [found.text[start:end] for start, end in found.marks]


async def test_a_short_text_is_shown_whole() -> None:
    cut = SAID[: SAID.index("11:05") + 2]

    assert await snippet(SAID, marked(cut, "Housekeeper")) == (SAID, ["Housekeeper"])


async def test_a_long_text_is_cut_between_words_only() -> None:
    body = f"{'Before. ' * 30}{SAID} {'After. ' * 30}"
    cut = body[body.index("usekeeper") : body.index("11:05") + 2]

    text, words = await snippet(body, marked(cut, "camera"))

    assert text == SAID[: SAID.index("11:05,") + len("11:05,")]
    assert words == ["camera"]


async def test_a_headline_that_is_not_in_the_text_is_left_as_it_is() -> None:
    assert await snippet("one thing", marked("another thing", "thing")) == (
        "another thing",
        ["thing"],
    )
