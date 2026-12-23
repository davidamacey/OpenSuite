"""Every query of the reader uses its index on a large index (the db tier).

The statements are the repository's own; EXPLAIN gets the SQL and parameters exactly as they
would be sent. ``MIGRATION_TEST_URL`` as in ``test_migrations.py``.
"""

from __future__ import annotations

import os
import random
from collections.abc import Iterator
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.pool import NullPool

from opensuite.portal.index import Window, reader
from opensuite.portal.schemas import SearchFilters
from scripts.bench_search import scratch_database, seed

pytestmark = [pytest.mark.db, pytest.mark.timeout(600)]

ITEMS = 200_000
LARGE = {"item", "item_embedding", "asset"}
ANY = SearchFilters()
# Word 1999 is the rarest of the seed: a few hundred of the items.
RARE = "w1999"
# Word 0 is the commonest: about half of the items.
COMMON = "w0"


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    with scratch_database(os.environ["MIGRATION_TEST_URL"]) as url:
        made = create_engine(url, poolclass=NullPool)
        with made.begin() as connection:
            seed(connection, ITEMS)
        yield made
        made.dispose()


def explain(engine: Engine, statement: reader.Query) -> list[dict[str, Any]]:
    """Every node of the statement's plan."""
    plans: list[Any] = []

    def capture(_c: Any, cursor: Any, sql: str, parameters: Any, _x: Any, _m: bool) -> None:
        cursor.execute("EXPLAIN (FORMAT JSON) " + sql, parameters)
        plans.append(cursor.fetchone()[0][0]["Plan"])

    with engine.connect() as connection:
        event.listen(connection, "before_cursor_execute", capture)
        connection.execute(statement)

    nodes, waiting = [], [plans[0]]
    while waiting:
        node = waiting.pop()
        nodes.append(node)
        waiting.extend(node.get("Plans", ()))
    return nodes


def assert_served_by(
    nodes: list[dict[str, Any]], index: str, large: frozenset[str] | set[str] = LARGE
) -> None:
    used = {node.get("Index Name") for node in nodes}
    scanned = {n["Relation Name"] for n in nodes if n["Node Type"].endswith("Seq Scan")}
    assert index in used, f"{index} is not used; indexes in the plan: {used}"
    assert not scanned & large, f"sequential scan of {scanned & large}"


def one(engine: Engine, sql: str) -> Any:
    with engine.connect() as connection:
        return connection.execute(text(sql)).scalar_one()


def test_the_words_are_found_through_the_gin_index(engine: Engine) -> None:
    nodes = explain(engine, reader.lexical_statement(RARE, ANY, 200))

    # Only the best matches are joined to their assets, each by its key.
    assert_served_by(nodes, "ix_item_search")
    assert_served_by(nodes, "pk_asset")


def test_a_common_word_ranks_only_its_newest_matches_read_backwards_by_key(engine: Engine) -> None:
    nodes = explain(engine, reader.lexical_statement(COMMON, ANY, 200))

    # Reading the newest items backwards stops after RANK_WINDOW matches; items are never
    # read whole.
    assert_served_by(nodes, "pk_item")


def test_a_common_word_is_ranked_within_its_newest_matches(engine: Engine) -> None:
    with engine.connect() as connection:
        newest = connection.execute(
            text(
                "SELECT id FROM item WHERE search @@ websearch_to_tsquery('english', :q) "
                "ORDER BY id DESC LIMIT 1000"
            ),
            {"q": COMMON},
        ).scalars()
        window = set(newest)
        found = connection.execute(reader.lexical_statement(COMMON, ANY, 200, window=1000))
        ids = [row.item_id for row in found]

    assert len(ids) == 200
    assert set(ids) <= window


@pytest.mark.parametrize("words", [COMMON, ""])
def test_the_newest_matches_are_read_in_time_order(engine: Engine, words: str) -> None:
    nodes = explain(engine, reader.newest_statement(words, ANY, 6))

    assert_served_by(nodes, "ix_asset_captured_at_id")
    assert_served_by(nodes, "ix_item_asset_id_start_s")


def test_the_newest_events_of_one_app_read_no_items_whole(engine: Engine) -> None:
    only = SearchFilters(app="openaudio")

    nodes = explain(engine, reader.newest_statement("", only, 5, "ext-"))

    assert_served_by(nodes, "ix_item_asset_id_start_s", large={"item", "item_embedding"})


def test_the_newest_matches_of_a_rare_word_read_no_table_whole(engine: Engine) -> None:
    nodes = explain(engine, reader.newest_statement(RARE, ANY, 6))

    # The planner may start from the words or from the newest assets; items are never scanned.
    scanned = {n.get("Relation Name") for n in nodes if n["Node Type"].endswith("Seq Scan")}
    assert not scanned & {"item", "item_embedding"}


def test_filtered_words_are_found_through_the_gin_index(engine: Engine) -> None:
    nodes = explain(engine, reader.lexical_statement(RARE, SearchFilters(app="openaudio"), 200))

    # A filter on the asset joins every match to its asset (one row per recording or photo, far
    # fewer than items). With a few hundred matches PostgreSQL hashes the whole asset table rather
    # than look each one up, which is cheaper (measured: 10k assets, 3.7 ms of a 17 ms query).
    assert_served_by(nodes, "ix_item_search", large={"item", "item_embedding"})


def test_the_nearest_vectors_come_from_the_vector_index(engine: Engine) -> None:
    random.seed(1)
    vector = [random.random() - 0.5 for _ in range(384)]

    nodes = explain(engine, reader.nearest_statement(vector, "synthetic@0", ANY, 200))

    assert_served_by(nodes, "ix_item_embedding_embedding")


def test_live_hits_are_found_by_their_external_ids(engine: Engine) -> None:
    ids = [f"ext-{n}" for n in range(3, 153, 3)]

    nodes = explain(engine, reader.external_ids_statement("opentranscribe", ids, ANY))

    assert_served_by(nodes, "uq_asset_source_id_external_id")


def test_snippets_are_read_by_key(engine: Engine) -> None:
    nodes = explain(engine, reader.snippets_statement(RARE, list(range(100, 120))))

    assert_served_by(nodes, "pk_item")


def test_the_context_of_a_page_is_one_index_query(engine: Engine) -> None:
    windows = [Window(asset_id, 0, 60) for asset_id in range(10, 22)]

    nodes = explain(engine, reader.context_statement(windows, reader.CONTEXT_PER_WINDOW))

    assert_served_by(nodes, "ix_item_asset_id_start_s")


def test_one_asset_is_found_by_its_public_id(engine: Engine) -> None:
    public_id = UUID(str(one(engine, "SELECT public_id FROM asset LIMIT 1")))

    nodes = explain(engine, reader.asset_statement(public_id))

    assert_served_by(nodes, "uq_asset_public_id")


def test_the_lines_around_a_time_come_from_the_asset_index(engine: Engine) -> None:
    nodes = explain(engine, reader.items_around_statement(500, t=60, span_s=60, limit=100))

    assert_served_by(nodes, "ix_item_asset_id_start_s")


def test_the_status_reads_no_large_table(engine: Engine) -> None:
    nodes = explain(engine, reader.sources_statement())

    assert not {node.get("Relation Name") for node in nodes} & LARGE
