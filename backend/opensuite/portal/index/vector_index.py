"""Q-resize: the vector index sized to its table and rebuilt without stopping search.

A ``vchordrq`` index splits the vectors into lists and a search reads only the nearest few.
VectorChord's sizing (https://vchord.pgsty.com/docs/vchord/usage/indexing/): one list under
100 000 rows, about rows / 500 lists up to 2 million, 4 to 8 times the square root above; probes
start at about 1 % of the lists. The lists are the k-means centres of the rows present when the
index is built, and migration 0001 builds it on an empty table, where VectorChord 1.5.0 makes
them up at random (``crates/k_means/src/quick.rs``). So the index is built again, here, once the
table has grown or shrunk past what its lists suit.

The new index is built beside the old one (``CREATE INDEX CONCURRENTLY``, which blocks no reads
or writes) and takes its place in one short transaction, so search always has an index. A
session advisory lock keeps two runs from overlapping.
"""

from __future__ import annotations

import asyncio
import logging
import math
import re
from dataclasses import dataclass
from typing import Literal

from pgvector.sqlalchemy import VECTOR
from sqlalchemy import Column, Index, MetaData, Select, Table, TextClause, func, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine
from sqlalchemy.schema import CreateIndex, DropIndex

from ..db.models import EMBEDDING_DIM, ItemEmbedding

log = logging.getLogger(__name__)

INDEX = "ix_item_embedding_embedding"
NEXT = "ix_item_embedding_embedding_next"
# pg_try_advisory_lock key: "OSVI" (OpenSuite vector index).
LOCK_KEY = 0x4F535649
EPSILON = 1.4  # as migration 0002 stores it: what Q-vec was measured with
TWO_MILLION = 2_000_000
REBUILD_RATIO = 2  # lists within this factor of the wanted number still fit
SWAP_TRIES = 3
SWAP_WAIT_S = 5.0

Outcome = Literal["locked", "fits", "rebuilt", "busy"]
_LISTS = re.compile(r"lists\s*=\s*\[\s*(\d*)\s*\]")


@dataclass(frozen=True)
class Sizing:
    """``min_rows``: one list below this; ``rows_per_list`` up to 2 million rows."""

    min_rows: int
    rows_per_list: int
    build_threads: int


@dataclass(frozen=True)
class Resize:
    """What a run did, and the lists before and after (0 is one list)."""

    outcome: Outcome
    rows: int
    lists: int
    wanted: int


def wanted_lists(rows: int, sizing: Sizing) -> int:
    """The lists VectorChord suggests for ``rows`` rows; 0 is one list."""
    if rows < sizing.min_rows:
        return 0
    if rows <= TWO_MILLION:
        return max(1, rows // sizing.rows_per_list)
    return round(4 * math.sqrt(rows))


def probes(lists: int) -> int:
    """About 1 % of the lists, at least one."""
    return max(1, math.ceil(lists / 100))


def fits(lists: int, wanted: int) -> bool:
    """True while the index needs no rebuild; within a factor of two it does not."""
    if lists == wanted:
        return True
    if not lists or not wanted:
        return False
    return max(lists, wanted) / min(lists, wanted) < REBUILD_RATIO


def lists_of(reloptions: list[str] | None) -> int:
    """The lists an index was built with, from its ``pg_class.reloptions``; 0 is one list."""
    for option in reloptions or ():
        if option.startswith("options="):
            found = _LISTS.search(option)
            return int(found.group(1)) if found and found.group(1) else 0
    return 0


def _options(lists: int, threads: int) -> str:
    """The build options, a TOML text of whole numbers only."""
    return (
        "$$\nresidual_quantization = true\n[build.internal]\n"
        f"lists = [{lists}]\nspherical_centroids = true\nbuild_threads = {threads}\n$$"
    )


def _index(name: str, lists: int, threads: int) -> Index:
    # A table of its own: an Index on the model's table would join the application's metadata.
    table = Table(
        ItemEmbedding.__tablename__, MetaData(), Column("embedding", VECTOR(EMBEDDING_DIM))
    )
    storage: dict[str, object] = {"epsilon": EPSILON}
    if lists:
        storage |= {"options": _options(lists, threads), "probes": f"'{probes(lists)}'"}
    return Index(
        name,
        table.c.embedding,
        postgresql_using="vchordrq",
        postgresql_ops={"embedding": "vector_cosine_ops"},
        postgresql_with=storage,
        postgresql_concurrently=True,
    )


def rows_statement() -> Select[int]:
    """Rows in the index: an index-only scan of ``pk_item_embedding``."""
    return select(func.count()).select_from(ItemEmbedding)


def reloptions_statement() -> TextClause:
    """The stored options of the index: one catalogue row."""
    return text("SELECT reloptions FROM pg_class WHERE oid = to_regclass(:name)").bindparams(
        name=INDEX
    )


_SWAP = (
    "SET LOCAL lock_timeout = '2s'",
    "DROP INDEX IF EXISTS ix_item_embedding_embedding",
    "ALTER INDEX ix_item_embedding_embedding_next RENAME TO ix_item_embedding_embedding",
)


async def _drop_next(connection: AsyncConnection) -> None:
    """A build that failed or was stopped leaves an invalid index; the next run drops it."""
    await connection.execute(DropIndex(_index(NEXT, 0, 1), if_exists=True))


async def _swap(engine: AsyncEngine) -> bool:
    """The new index replaces the old in one transaction; False when the lock was not had."""
    for attempt in range(SWAP_TRIES):
        try:
            async with engine.begin() as connection:
                for statement in _SWAP:
                    await connection.execute(text(statement))
            return True
        except OperationalError as error:  # lock_not_available: a long search holds the table
            log.warning("vector index swap waits (%s), try %d", type(error).__name__, attempt + 1)
            await asyncio.sleep(SWAP_WAIT_S)
    return False


async def resize(engine: AsyncEngine, sizing: Sizing) -> Resize:
    """Build the index again with the lists its rows want, if its own no longer fit."""
    autocommit = engine.execution_options(isolation_level="AUTOCOMMIT")
    async with autocommit.connect() as connection:
        lock = text("SELECT pg_try_advisory_lock(:key)").bindparams(key=LOCK_KEY)
        if not (await connection.execute(lock)).scalar_one():
            return Resize("locked", 0, 0, 0)
        try:
            rows = (await connection.execute(rows_statement())).scalar_one()
            options = (await connection.execute(reloptions_statement())).scalar_one_or_none()
            lists, wanted = lists_of(options), wanted_lists(rows, sizing)
            if fits(lists, wanted):
                return Resize("fits", rows, lists, wanted)
            log.info("vector index: %d rows, %d lists, building %d", rows, lists, wanted)
            await _drop_next(connection)
            await connection.execute(CreateIndex(_index(NEXT, wanted, sizing.build_threads)))
            if not await _swap(engine):
                await _drop_next(connection)
                return Resize("busy", rows, lists, wanted)
            return Resize("rebuilt", rows, lists, wanted)
        finally:
            unlock = text("SELECT pg_advisory_unlock(:key)").bindparams(key=LOCK_KEY)
            await connection.execute(unlock)
