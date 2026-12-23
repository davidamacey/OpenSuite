"""The reader against a real PostgreSQL with VectorChord (the db tier).

``MIGRATION_TEST_URL`` as in ``test_migrations.py``.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Iterator
from datetime import date
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from opensuite.portal.db.session import session_factory
from opensuite.portal.index import Window
from opensuite.portal.index.reader import SqlIndexReader
from opensuite.portal.schemas import SearchFilters
from scripts.bench_search import scratch_database

pytestmark = pytest.mark.db

ANY = SearchFilters()

# Two assets: a recording with three lines and a sound event, and a photo with a face. Events
# and faces carry only a label, as the writer stores them.
ROWS = """
INSERT INTO source (producer_id, account, asset_count, item_count)
SELECT id, 'reader', 1, 3 FROM producer WHERE key IN ('opentranscribe', 'openprocessor');
INSERT INTO person (source_id, external_id, name)
SELECT s.id, 'p1', 'Ann' FROM source s JOIN producer p ON p.id = s.producer_id
WHERE p.key = 'openprocessor';
INSERT INTO asset (source_id, external_id, kind, title, captured_at, fingerprint)
SELECT s.id, CASE p.key WHEN 'opentranscribe' THEN 'talk' ELSE 'photo' END,
       CASE p.key WHEN 'opentranscribe' THEN 'recording' ELSE 'photo' END,
       CASE p.key WHEN 'opentranscribe' THEN 'Kitchen talk' ELSE 'Beach' END,
       CASE p.key WHEN 'opentranscribe' THEN timestamptz '2025-05-05 10:00+00'
                  ELSE timestamptz '2026-07-07 10:00+00' END, 'f'
FROM source s JOIN producer p ON p.id = s.producer_id;
INSERT INTO track (asset_id, kind, fingerprint)
SELECT id, CASE kind WHEN 'photo' THEN 'face' ELSE 'transcript' END, 'f' FROM asset;
INSERT INTO track (asset_id, kind, fingerprint)
SELECT id, 'event', 'f' FROM asset WHERE kind = 'recording';
INSERT INTO item (track_id, asset_id, kind, start_s, end_s, label)
SELECT t.id, t.asset_id, 'event', 600, 604, 'glass breaking' FROM track t WHERE t.kind = 'event';
INSERT INTO item (track_id, asset_id, kind, start_s, end_s, text, speaker)
SELECT t.id, t.asset_id, t.kind, line.start_s, line.start_s + 4, line.text, 'Bo'
FROM track t CROSS JOIN (VALUES (0, 'the kettle is boiling'), (30, 'walk the dog later'),
                                (500, 'good night')) AS line(start_s, text)
WHERE t.kind = 'transcript';
INSERT INTO item (track_id, asset_id, kind, label, person_id)
SELECT t.id, t.asset_id, 'face', 'Ann', (SELECT id FROM person) FROM track t WHERE t.kind = 'face';
INSERT INTO embed_model (name, revision, dim)
VALUES ('synthetic@0', '0', 384), ('earlier@1', '1', 384);
INSERT INTO item_embedding (item_id, model_id, embedding)
SELECT id, (SELECT id FROM embed_model WHERE name = 'synthetic@0'),
       (ARRAY[CASE WHEN text = 'good night' THEN 1 ELSE 0 END, 1] || array_fill(0, ARRAY[382]))
       ::vector
FROM item;
-- One line still has the vector of an earlier model, closer to the test's query than any other.
UPDATE item_embedding SET model_id = (SELECT id FROM embed_model WHERE name = 'earlier@1'),
       embedding = (ARRAY[1, 1] || array_fill(0, ARRAY[382]))::vector
WHERE item_id = (SELECT id FROM item WHERE text = 'the kettle is boiling');
"""


@pytest.fixture(scope="module")
def url() -> Iterator[str]:
    with scratch_database(os.environ["MIGRATION_TEST_URL"]) as made:
        engine = create_engine(made, poolclass=NullPool)
        with engine.begin() as connection:
            connection.execute(text(ROWS))
        engine.dispose()
        yield made


@pytest.fixture
async def reader(url: str) -> AsyncIterator[SqlIndexReader]:
    engine = create_async_engine(url, poolclass=NullPool)
    async with session_factory(engine)() as session:
        yield SqlIndexReader(session, lambda: "synthetic@0")
    await engine.dispose()


async def test_words_find_their_line_and_filters_narrow_it(reader: SqlIndexReader) -> None:
    [found] = await reader.lexical("dog", ANY, 10)

    assert (found.asset.external_id, found.asset.producer, found.start_s) == (
        "talk",
        "opentranscribe",
        30,
    )
    for filters in (
        SearchFilters(app="openprocessor"),
        SearchFilters(date_from=date(2026, 1, 1)),
        SearchFilters(date_to=date(2025, 5, 4)),
        SearchFilters(kind=["face", "photo"]),
        SearchFilters(speaker="Ann"),
    ):
        assert await reader.lexical("dog", filters, 10) == [], filters
    for filters in (SearchFilters(kind=["said"]), SearchFilters(date_to=date(2025, 5, 5))):
        assert len(await reader.lexical("dog", filters, 10)) == 1, filters


async def test_a_face_is_found_with_its_person(reader: SqlIndexReader) -> None:
    [found] = await reader.lexical("Ann", SearchFilters(kind=["photo"]), 10)

    assert (found.kind, found.person, found.start_s) == ("face", "Ann", None)


async def test_the_closest_vector_comes_first(reader: SqlIndexReader) -> None:
    vector = [1.0, 1.0] + [0.0] * 382

    found = await reader.nearest(vector, SearchFilters(kind=["said"]), 10)

    assert [c.start_s for c in found] == [500, 30]


async def test_a_vector_of_another_model_is_never_returned(reader: SqlIndexReader) -> None:
    vector = [1.0, 1.0] + [0.0] * 382

    found = await reader.nearest(vector, ANY, 10)
    [by_words] = await reader.lexical("kettle", ANY, 10)

    assert by_words.item_id not in [c.item_id for c in found]


async def test_live_hits_map_to_assets_only_where_the_filters_allow(
    reader: SqlIndexReader,
) -> None:
    ids = ["photo", "gone"]

    found = await reader.by_external_ids("openprocessor", ids, ANY)

    assert list(found) == ["photo"]
    for filters in (SearchFilters(kind=["video"]), SearchFilters(kind=["face"])):
        assert await reader.by_external_ids("openprocessor", ids, filters) == {}, filters
    assert await reader.by_external_ids("openaudio", ids, ANY) == {}


async def test_a_snippet_marks_the_matched_word(reader: SqlIndexReader) -> None:
    [found] = await reader.lexical("dogs", ANY, 10)

    snippet = (await reader.snippets("dogs", [found.item_id]))[found.item_id]

    [(start, end)] = snippet.marks
    assert (snippet.text, snippet.text[start:end]) == ("walk the dog later", "dog")


async def test_an_item_with_only_a_label_has_its_snippet_from_the_label(
    reader: SqlIndexReader,
) -> None:
    [found] = await reader.lexical("glass", ANY, 10)

    snippet = (await reader.snippets("glass", [found.item_id]))[found.item_id]

    [(start, end)] = snippet.marks
    assert (snippet.text, snippet.text[start:end]) == ("glass breaking", "glass")


async def test_each_window_gets_its_own_lines(reader: SqlIndexReader) -> None:
    [found] = await reader.lexical("dog", ANY, 10)
    asset = found.asset.id

    windows = [Window(asset, 490, 520), Window(asset, 0, 40), Window(asset, 100, 200)]
    near = await reader.context(windows)

    assert [[item.text for item in lines] for lines in near] == [
        ["good night"],
        ["the kettle is boiling", "walk the dog later"],
        [],
    ]


async def test_an_asset_and_the_lines_around_a_time(reader: SqlIndexReader) -> None:
    [found] = await reader.lexical("dog", ANY, 10)

    asset = await reader.asset(found.asset.public_id)
    lines = await reader.items_around(found.asset.id, t=30, span_s=10, limit=100)

    assert asset is not None
    assert asset.title == "Kitchen talk"
    assert [line.text for line in lines] == ["walk the dog later"]
    assert await reader.asset(uuid4()) is None


async def test_every_source_is_listed(reader: SqlIndexReader) -> None:
    rows = await reader.sources()

    assert [(r.producer, r.account, r.asset_count, r.failures) for r in rows] == [
        ("opentranscribe", "reader", 1, 0),
        ("openprocessor", "reader", 1, 0),
    ]


async def test_the_newest_matching_assets_come_first(reader: SqlIndexReader) -> None:
    anything = await reader.newest("", ANY, 5)
    kettle = await reader.newest("kettle photo", ANY, 5)
    nothing = await reader.newest("zeppelin", ANY, 5)

    assert [c.asset.external_id for c in anything] == ["photo", "talk"]
    # Any one of the words is enough.
    assert [c.asset.external_id for c in kettle] == ["talk"]
    assert nothing == []


async def test_the_newest_keeps_to_the_filters(reader: SqlIndexReader) -> None:
    older = await reader.newest("", SearchFilters(to=date(2025, 12, 31)), 5)
    photos = await reader.newest("", SearchFilters(kind=["photo"]), 5)

    assert [c.asset.external_id for c in older] == ["talk"]
    assert [c.asset.external_id for c in photos] == ["photo"]


async def test_the_newest_can_be_kept_to_one_kind_of_identifier(reader: SqlIndexReader) -> None:
    found = await reader.newest("", ANY, 5, external_prefix="ta")

    assert [c.asset.external_id for c in found] == ["talk"]
