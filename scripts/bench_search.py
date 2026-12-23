#!/usr/bin/env python3
"""Time search over a large synthetic index, through the service layer.

usage: bench_search.py [--items 1000000] [--queries 200] [--keep NAME] [--url postgresql+psycopg://...]

Makes a database of its own on the server of ``--url`` (default ``MIGRATION_TEST_URL``: the
test stack), migrates and fills it, sizes the vector index as the hourly maintenance task would,
runs the queries with no live producers and drops it.
``--keep NAME`` fills a database of that name once and keeps it: a later run with the same name
migrates it to head and measures again without seeding (1 M items take about six minutes).
Drop it when done. Fails when the 95th percentile is above the target. The db tests use the
same seed.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import secrets
import statistics
import sys
import time
import uuid
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import cast

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

import numpy as np
from alembic import command
from alembic.config import Config
from redis.asyncio import Redis
from sqlalchemy import Connection, create_engine, make_url, text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from opensuite.portal.db.models import EMBEDDING_DIM
from opensuite.portal.db.session import session_factory
from opensuite.portal.index.reader import SqlIndexReader
from opensuite.portal.index.vector_index import Sizing, resize
from opensuite.portal.schemas import SearchParams
from opensuite.portal.search.service import Apps, QueryVectors, Search
from opensuite.portal.settings import PortalSettings

BACKEND = Path(__file__).resolve().parents[1] / "backend"
TARGET_P95_MS = 300.0
# As the writer names a model: "name@revision".
MODEL = "synthetic@0"
ITEMS_PER_ASSET = 20
VOCABULARY = 2000
WORDS_PER_ITEM = 8

# One source per producer; the assets' kinds follow their producer.
_SOURCES = """
INSERT INTO source (producer_id, account, last_success_at)
SELECT id, 'reader', now() FROM producer
"""
_ASSETS = """
INSERT INTO asset (source_id, external_id, kind, title, duration_s, captured_at, fingerprint)
SELECT s.id, 'ext-' || n,
       CASE p.key WHEN 'opentranscribe' THEN 'recording' WHEN 'openaudio' THEN 'audio'
                  ELSE CASE n % 2 WHEN 0 THEN 'photo' ELSE 'video' END END,
       'Asset ' || n, 600, now() - (n % 2000) * interval '1 day', 'f'
FROM generate_series(1, :assets) AS n
JOIN producer p ON p.id = 1 + (n % 3)
JOIN source s ON s.producer_id = p.id
"""
_TRACKS = """
INSERT INTO track (asset_id, kind, fingerprint)
SELECT a.id, k.kind, 'f' FROM asset a
CROSS JOIN unnest(ARRAY['transcript', 'event', 'face']) AS k(kind)
"""
# Words are skewed (cube of a uniform number), so some are common and most are rare. The
# reference to n in the lateral subquery makes it run again for every row. As the writer stores
# them: only spoken lines have text, events and faces carry their words in the label.
_ITEMS = """
INSERT INTO item (track_id, asset_id, kind, start_s, end_s, text, label, speaker)
SELECT t.id, t.asset_id, t.kind, n.slot * 6, n.slot * 6 + 5,
       CASE WHEN t.kind = 'transcript' THEN w.words ELSE '' END,
       CASE WHEN t.kind <> 'transcript' THEN w.words END,
       'Speaker ' || (n.i % 7)
FROM (SELECT i, 1 + (i - 1) / :per_asset AS asset_number, (i - 1) % :per_asset AS slot
      FROM generate_series(1, :items) AS i) AS n
JOIN track t ON t.asset_id = n.asset_number
  AND t.kind = CASE WHEN n.slot < 16 THEN 'transcript' WHEN n.slot < 19 THEN 'event'
                    ELSE 'face' END
CROSS JOIN LATERAL (
  SELECT string_agg('w' || floor(power(random(), 3) * :vocabulary)::int, ' ') AS words
  FROM generate_series(1, :words + 0 * n.i)) AS w
"""
_VECTORS = """
INSERT INTO item_embedding (item_id, model_id, embedding)
SELECT item.id, (SELECT id FROM embed_model LIMIT 1),
       (SELECT array_agg(random() - 0.5) FROM generate_series(1, :dim + 0 * item.id))::vector
FROM item
"""


def _migrate(url: str) -> None:
    config = Config(str(BACKEND / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    command.upgrade(config, "head")


@contextmanager
def scratch_database(server_url: str) -> Iterator[str]:
    """A migrated database of its own, dropped afterwards."""
    server = make_url(server_url)
    name = f"scratch_{uuid.uuid4().hex}"
    admin = create_engine(server, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    with admin.connect() as connection:
        connection.execute(text(f'CREATE DATABASE "{name}"'))
    try:
        url = server.set(database=name).render_as_string(hide_password=False)
        _migrate(url)
        yield url
    finally:
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
        admin.dispose()


def kept_database(server_url: str, name: str, items: int) -> str:
    """The database ``name``, migrated to head and holding ``items`` items; seeded only once."""
    server = make_url(server_url)
    admin = create_engine(server, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    with admin.connect() as connection:
        found = connection.execute(
            text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": name}
        ).first()
        if not found:
            connection.execute(text(f'CREATE DATABASE "{name}"'))
    admin.dispose()
    url = server.set(database=name).render_as_string(hide_password=False)
    _migrate(url)
    engine = create_engine(url, poolclass=NullPool)
    with engine.begin() as connection:
        held = connection.execute(text("SELECT count(*) FROM item")).scalar_one()
        if not held:
            _timed_seed(connection, items)
        elif held != items:
            raise SystemExit(f"{name} holds {held} items, not {items}: drop it or give --items")
    engine.dispose()
    return url


def _timed_seed(connection: Connection, items: int) -> None:
    started = time.perf_counter()
    seed(connection, items)
    print(f"seeded {items} items in {time.perf_counter() - started:.0f} s")


def seed(connection: Connection, items: int) -> None:
    """Fill an empty index with ``items`` items and their vectors, then ANALYZE."""
    values = {
        "assets": max(3, items // ITEMS_PER_ASSET),
        "items": items,
        "per_asset": ITEMS_PER_ASSET,
        "vocabulary": VOCABULARY,
        "words": WORDS_PER_ITEM,
        "dim": EMBEDDING_DIM,
        "model": MODEL,
    }
    connection.execute(text("SELECT setseed(0.5)"))
    connection.execute(
        text("INSERT INTO embed_model (name, revision, dim) VALUES (:model, '0', :dim)"),
        values,
    )
    for statement in (_SOURCES, _ASSETS, _TRACKS, _ITEMS, _VECTORS):
        connection.execute(text(statement), values)
    connection.execute(text("ANALYZE"))


class _NoCache:
    async def get(self, key: str) -> None:
        return None

    async def set(self, key: str, value: str, ex: int | None = None) -> None:
        return None


class _RandomModel:
    model_name, revision = MODEL.split("@")
    dim = EMBEDDING_DIM

    def __init__(self, rng: np.random.Generator) -> None:
        self._rng = rng

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [await self.embed_query(t) for t in texts]

    async def embed_query(self, text: str) -> list[float]:
        return [float(x) - 0.5 for x in self._rng.random(self.dim)]


def _query(rng: np.random.Generator, number: int) -> str:
    words = [f"w{int(rng.random() ** 3 * VOCABULARY)}" for _ in range(1 + number % 2)]
    return " ".join(words)


async def _size_vector_index(url: str) -> None:
    """What the maintenance task does once the library has grown to this size."""
    settings = PortalSettings()
    sizing = Sizing(
        min_rows=settings.vector_index_min_rows,
        rows_per_list=settings.vector_index_rows_per_list,
        build_threads=settings.vector_index_build_threads,
    )
    engine = create_async_engine(url, poolclass=NullPool)
    started = time.perf_counter()
    try:
        done = await resize(engine, sizing)
    finally:
        await engine.dispose()
    print(
        f"vector index: {done.outcome}, {done.lists} -> {done.wanted} lists "
        f"in {time.perf_counter() - started:.0f} s"
    )


async def _time_queries(url: str, queries: int) -> list[float]:
    settings = PortalSettings.model_validate({"cursor_secret": secrets.token_hex()})
    timeout = f"-c statement_timeout={settings.db_statement_timeout_ms}"
    engine = create_async_engine(url, connect_args={"options": timeout})
    rng = np.random.default_rng(0)
    vectors = QueryVectors(cast(Redis, _NoCache()), settings, load=lambda _: _RandomModel(rng))
    sessions = session_factory(engine)
    spent = []
    try:
        for number in range(queries):
            params = SearchParams(q=_query(rng, number))
            started = time.perf_counter()
            async with sessions() as session:
                service = Search(
                    SqlIndexReader(session, lambda: vectors.model), Apps((), ()), vectors, settings
                )
                await service.search(params, host="bench.test")
            spent.append((time.perf_counter() - started) * 1000)
    finally:
        await engine.dispose()
    return spent


def main() -> int:
    """Seed, measure, report; 1 when the target is missed."""
    parser = argparse.ArgumentParser(description="Time search on a synthetic index.")
    parser.add_argument("--items", type=int, default=1_000_000)
    parser.add_argument("--queries", type=int, default=200)
    parser.add_argument("--keep", metavar="NAME", help="seed this database once and keep it")
    parser.add_argument("--url", default=os.environ.get("MIGRATION_TEST_URL"))
    args = parser.parse_args()
    if not args.url:
        parser.error("give --url or set MIGRATION_TEST_URL")
    if args.keep:
        url = kept_database(args.url, args.keep, args.items)
        asyncio.run(_size_vector_index(url))
        spent = asyncio.run(_time_queries(url, args.queries))
    else:
        with scratch_database(args.url) as url:
            engine = create_engine(url, poolclass=NullPool)
            with engine.begin() as connection:
                _timed_seed(connection, args.items)
            engine.dispose()
            asyncio.run(_size_vector_index(url))
            spent = asyncio.run(_time_queries(url, args.queries))
    p95 = statistics.quantiles(spent, n=20)[-1]
    print(
        f"{len(spent)} queries: median {statistics.median(spent):.0f} ms, p95 {p95:.0f} ms, "
        f"max {max(spent):.0f} ms (target p95 <= {TARGET_P95_MS:.0f} ms)"
    )
    return 0 if p95 <= TARGET_P95_MS else 1


if __name__ == "__main__":
    raise SystemExit(main())
