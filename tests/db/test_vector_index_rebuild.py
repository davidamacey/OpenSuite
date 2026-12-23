"""The vector index rebuilt to its table's size on a real PostgreSQL with VectorChord (db tier).

``MIGRATION_TEST_URL`` as in ``test_migrations.py``. The thresholds are scaled down so that a
few thousand items stand for a large table.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Iterator

import pytest
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.pool import NullPool

from opensuite.portal.index import vector_index
from opensuite.portal.index.vector_index import Sizing, resize
from scripts.bench_search import scratch_database, seed

pytestmark = [pytest.mark.db, pytest.mark.timeout(300)]

ITEMS = 4000
SMALL = Sizing(min_rows=1000, rows_per_list=100, build_threads=2)  # 4000 vectors: 40 lists
INDEXES = """
SELECT c.relname, c.reloptions, i.indisvalid FROM pg_index i
JOIN pg_class c ON c.oid = i.indexrelid
WHERE i.indrelid = 'item_embedding'::regclass
  AND c.relam = (SELECT oid FROM pg_am WHERE amname = 'vchordrq')
"""

# Q-vec's shape; the reader's own statement is checked at scale in test_query_plans.py.
NEAREST = """
EXPLAIN SELECT item_id FROM item_embedding
ORDER BY embedding <=> (SELECT embedding FROM item_embedding WHERE item_id = 7) LIMIT 50
"""


@pytest.fixture
def database() -> Iterator[str]:
    with scratch_database(os.environ["MIGRATION_TEST_URL"]) as url:
        made = create_engine(url, poolclass=NullPool)
        with made.begin() as connection:
            seed(connection, ITEMS)
        made.dispose()
        yield url


@pytest.fixture
def sync_engine(database: str) -> Iterator[Engine]:
    made = create_engine(database, poolclass=NullPool)
    yield made
    made.dispose()


@pytest.fixture
async def engine(database: str) -> AsyncIterator[AsyncEngine]:
    made = create_async_engine(database, poolclass=NullPool)
    yield made
    await made.dispose()


def vector_indexes(engine: Engine) -> list[tuple[str, int, bool]]:
    with engine.connect() as connection:
        rows = connection.execute(text(INDEXES)).all()
    return [(name, vector_index.lists_of(options), valid) for name, options, valid in rows]


async def test_an_outgrown_index_is_built_again_with_its_lists_and_takes_the_old_ones_place(
    engine: AsyncEngine, sync_engine: Engine
) -> None:
    done = await resize(engine, SMALL)

    assert (done.outcome, done.rows, done.lists, done.wanted) == ("rebuilt", ITEMS, 0, 40)
    assert vector_indexes(sync_engine) == [(vector_index.INDEX, 40, True)]
    with sync_engine.connect() as connection:
        options = connection.execute(text(INDEXES)).one().reloptions
    assert "probes=1" in options
    assert "epsilon=1.4" in options
    with sync_engine.connect() as connection:
        plan = "\n".join(connection.execute(text(NEAREST)).scalars())
    assert f"Index Scan using {vector_index.INDEX}" in plan


async def test_an_index_that_fits_is_left_alone(engine: AsyncEngine, sync_engine: Engine) -> None:
    await resize(engine, SMALL)
    with sync_engine.connect() as connection:
        before = connection.execute(text("SELECT to_regclass(:n)::oid"), {"n": vector_index.INDEX})
        oid = before.scalar_one()

    done = await resize(engine, SMALL)

    assert done.outcome == "fits"
    with sync_engine.connect() as connection:
        after = connection.execute(text("SELECT to_regclass(:n)::oid"), {"n": vector_index.INDEX})
        assert after.scalar_one() == oid


async def test_a_run_while_another_holds_the_lock_does_nothing(
    engine: AsyncEngine, sync_engine: Engine
) -> None:
    with sync_engine.connect() as other:
        other.execute(text("SELECT pg_advisory_lock(:k)"), {"k": vector_index.LOCK_KEY})

        done = await resize(engine, SMALL)

    assert done.outcome == "locked"
    assert vector_indexes(sync_engine) == [(vector_index.INDEX, 0, True)]


async def test_a_build_left_by_a_stopped_run_is_dropped_first(
    engine: AsyncEngine, sync_engine: Engine
) -> None:
    with sync_engine.begin() as connection:
        connection.execute(
            text(
                "CREATE INDEX ix_item_embedding_embedding_next ON item_embedding "
                "USING vchordrq (embedding vector_cosine_ops)"
            )
        )

    done = await resize(engine, SMALL)

    assert done.outcome == "rebuilt"
    assert vector_indexes(sync_engine) == [(vector_index.INDEX, 40, True)]
