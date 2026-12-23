"""The signed page cursor, and paging through a search with it."""

from __future__ import annotations

import base64
from collections.abc import Callable

import pytest
from test_fusion import CURSOR_SECRET, MemoryReader, asset, candidate, search_service

from opensuite.portal.errors import PortalError
from opensuite.portal.schemas import SearchFilters, SearchParams
from opensuite.portal.search.cursor import Position, decode, encode, query_hash

POSITION = Position(score=0.0321, captured=1700000000.0, key="a@0-2000")


def test_a_cursor_gives_back_its_position() -> None:
    cursor = encode("secret", "hash", POSITION)

    assert decode("secret", "hash", cursor) == POSITION


def tampered(cursor: str) -> str:
    body, _, signature = cursor.partition(".")
    raw = base64.urlsafe_b64decode(body + "=" * (-len(body) % 4))
    changed = base64.urlsafe_b64encode(raw.replace(b"a@0", b"b@0")).decode().rstrip("=")
    return f"{changed}.{signature}"


@pytest.mark.parametrize(
    ("secret", "digest", "change"),
    [
        ("other-secret", "hash", lambda c: c),
        ("secret", "other-search", lambda c: c),
        ("secret", "hash", tampered),
        ("secret", "hash", lambda c: "not a cursor"),
        ("secret", "hash", lambda c: "ü.ü"),
        ("secret", "hash", lambda c: ""),
    ],
)
def test_a_cursor_that_does_not_fit_is_refused(
    secret: str, digest: str, change: Callable[[str], str]
) -> None:
    cursor = change(encode("secret", "hash", POSITION))

    with pytest.raises(PortalError) as refused:
        decode(secret, digest, cursor)

    assert (refused.value.status, refused.value.code) == (400, "cursor_invalid")


def test_the_hash_follows_the_search_and_not_the_order_of_its_chips() -> None:
    one = query_hash("dog", SearchFilters(kind=["said", "face"]))

    assert one == query_hash("dog", SearchFilters(kind=["face", "said"]))
    assert one != query_hash("cat", SearchFilters(kind=["said", "face"]))
    assert one != query_hash("dog", SearchFilters(kind=["said"]))


async def test_pages_follow_each_other_without_gaps_or_repeats() -> None:
    reader = MemoryReader(lexical=[candidate(n, asset(n)) for n in range(1, 8)])
    service = search_service(reader)

    pages, cursor = [], None
    for _ in range(4):
        page = await service.search(SearchParams(q="dog", limit=3, cursor=cursor), host="nas")
        pages.append([m.asset.id.int for m in page.moments])
        cursor = page.next_cursor
        if cursor is None:
            break

    assert pages == [[1, 2, 3], [4, 5, 6], [7]]


async def test_the_cursor_of_another_search_is_refused_before_any_query() -> None:
    reader = MemoryReader(lexical=[candidate(n, asset(n)) for n in range(1, 3)])
    service = search_service(reader)
    first = await service.search(SearchParams(q="dog", limit=1), host="nas")
    reader.queries.clear()
    assert first.next_cursor

    with pytest.raises(PortalError) as refused:
        await service.search(SearchParams(q="cat", cursor=first.next_cursor), host="nas")

    assert refused.value.code == "cursor_invalid"
    assert reader.queries == []


async def test_without_the_cursor_secret_a_second_page_is_not_ready() -> None:
    reader = MemoryReader(lexical=[candidate(n, asset(n)) for n in range(1, 3)])

    with pytest.raises(PortalError) as refused:
        await search_service(reader, cursor_secret=None).search(
            SearchParams(q="dog", limit=1), host="nas"
        )

    assert refused.value.code == "not_ready"
    assert CURSOR_SECRET not in refused.value.message
