"""The writer repository on a real PostgreSQL 18 with VectorChord (the db tier).

Needs ``MIGRATION_TEST_URL``, as the migration tests do, whose database fixtures it shares.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
import test_migrations
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.pool import NullPool

from opensuite.portal.db.session import session_factory
from opensuite.portal.index import DeleteGuardError, PassResult, writer
from opensuite.portal.producers.models import (
    AssetDoc,
    AssetRef,
    ItemDoc,
    PersonDoc,
    TrackDoc,
)

pytestmark = [pytest.mark.db, pytest.mark.timeout(300)]

SEEDED_SOURCES = 10
SEEDED_ASSETS = 20_000
ITEMS_PER_ASSET = 10
# One run a minute: 140 of them are older than the 69 days the plan test prunes.
SEEDED_RUNS = 99_500

# The migration tests' fixtures: a fresh database each, and its Alembic config.
database = test_migrations.database
config = test_migrations.config


@pytest.fixture
async def engine(config: Config, database: str) -> AsyncIterator[AsyncEngine]:
    command.upgrade(config, "head")
    made = create_async_engine(database, poolclass=NullPool)
    yield made
    await made.dispose()


@pytest.fixture
def index(engine: AsyncEngine) -> writer.PostgresIndexWriter:
    return writer.PostgresIndexWriter(session_factory(engine), delete_floor=3)


async def rows(engine: AsyncEngine, sql: str) -> list[Any]:
    async with engine.connect() as connection:
        return list((await connection.execute(text(sql))).all())


def ref(external_id: str, fingerprint: str = "1", group: str = "") -> AssetRef:
    return AssetRef(external_id=external_id, kind="audio", fingerprint=fingerprint, group=group)


def doc(external_id: str, *tracks: TrackDoc, title: str = "A title") -> AssetDoc:
    return AssetDoc(external_id=external_id, kind="audio", title=title, tracks=tracks)


def track(kind: str, *texts: str, person: str | None = None) -> TrackDoc:
    return TrackDoc(
        kind=kind,
        items=tuple(
            ItemDoc(start_s=n, end_s=n + 1, text=t, person_external_id=person)
            for n, t in enumerate(texts)
        ),
    )


async def source(index: writer.PostgresIndexWriter, account: str = "") -> int:
    return (await index.ensure_source("openaudio", account)).source_id


# --- sources, lease and runs ------------------------------------------------------------------


async def test_a_known_source_uses_no_further_identity_values(
    index: writer.PostgresIndexWriter, engine: AsyncEngine
) -> None:
    first = await source(index)
    for _ in range(3):
        assert await source(index) == first

    assert await source(index, "other") == first + 1  # smallint: nothing may be wasted


async def test_a_lease_is_exclusive_until_it_ends(index: writer.PostgresIndexWriter) -> None:
    source_id = await source(index)

    assert await index.take_lease(source_id, "a", 60)
    assert not await index.take_lease(source_id, "b", 60)
    await index.finish_pass(source_id, "a", PassResult(datetime.now(UTC)), backoff_cap_s=900)
    assert await index.take_lease(source_id, "b", 60)


async def test_failures_close_the_source_for_a_growing_time(
    index: writer.PostgresIndexWriter, engine: AsyncEngine
) -> None:
    source_id = await source(index)
    waits = []
    for _ in range(2):
        async with engine.begin() as connection:
            await connection.execute(text("UPDATE source SET next_attempt_at = NULL"))
        assert await index.take_lease(source_id, "a", 60)
        failed = PassResult(datetime.now(UTC), error_code="unavailable")
        await index.finish_pass(source_id, "a", failed, backoff_cap_s=900)
        ((failures, wait),) = await rows(
            engine,
            "SELECT failures, extract(epoch FROM next_attempt_at - now()) FROM source",
        )
        waits.append((failures, round(float(wait) / 10) * 10))

    assert waits == [(1, 60), (2, 120)]
    assert not await index.take_lease(source_id, "a", 60)
    statuses = await rows(engine, "SELECT status, error_code FROM sync_run")
    assert statuses == [("failed", "unavailable")] * 2


async def test_a_successful_full_pass_stores_the_groups(index: writer.PostgresIndexWriter) -> None:
    source_id = await source(index)
    started = datetime.now(UTC)
    assert await index.take_lease(source_id, "a", 60)

    result = PassResult(started, full=True, groups={"2026": 4})
    await index.finish_pass(source_id, "a", result, backoff_cap_s=900)

    cursor = await index.ensure_source("openaudio", "")
    assert cursor.groups == {"2026": 4}
    assert cursor.last_full_at == started


async def test_old_runs_are_deleted(index: writer.PostgresIndexWriter, engine: AsyncEngine) -> None:
    source_id = await source(index)
    for age in (40, 1):
        await index.finish_pass(
            source_id, "a", PassResult(datetime.now(UTC) - timedelta(days=age)), backoff_cap_s=900
        )

    assert await index.prune_runs(30) == 1
    assert len(await rows(engine, "SELECT 1 FROM sync_run")) == 1


# --- assets, tracks and items -------------------------------------------------------------------


async def test_saving_an_asset_writes_its_title_item_and_counts(
    index: writer.PostgresIndexWriter, engine: AsyncEngine
) -> None:
    source_id = await source(index)

    await index.save_asset(source_id, ref("a"), doc("a", track("transcript", "one\x00", "two")))

    items = await rows(engine, "SELECT kind, text FROM item ORDER BY kind, text")
    assert items == [("title", "A title"), ("transcript", "one"), ("transcript", "two")]
    assert await rows(engine, "SELECT asset_count, item_count FROM source") == [(1, 3)]
    assert await index.fingerprints(source_id, ["a", "b"]) == {"a": "1"}


async def test_only_a_changed_track_is_replaced(
    index: writer.PostgresIndexWriter, engine: AsyncEngine
) -> None:
    source_id = await source(index)
    first = doc("a", track("transcript", "one"), track("caption", "old", "older"))
    await index.save_asset(source_id, ref("a"), first)
    before: dict[str, UUID] = dict(await rows(engine, "SELECT text, public_id FROM item"))

    await index.save_asset(
        source_id, ref("a", "2"), doc("a", track("transcript", "one"), track("caption", "new"))
    )

    after = dict(await rows(engine, "SELECT text, public_id FROM item"))
    assert set(after) == {"A title", "one", "new"}
    assert after["one"] == before["one"]
    assert after["A title"] == before["A title"]
    assert await rows(engine, "SELECT asset_count, item_count FROM source") == [(1, 3)]


def labelled(kind: str, label: str, person: str | None = None) -> TrackDoc:
    """As OpenAudio and OpenProcessor give events, objects and faces: a label and no text."""
    item = ItemDoc(start_s=0, end_s=1, label=label, person_external_id=person)
    return TrackDoc(kind=kind, items=(item,))


async def test_a_renamed_person_relabels_their_items_and_marks_them(
    index: writer.PostgresIndexWriter, engine: AsyncEngine
) -> None:
    source_id = await source(index)
    await index.upsert_people(source_id, [PersonDoc(external_id="p1", name="Ann")])
    said = track("transcript", "hello", person="p1")
    await index.save_asset(source_id, ref("a"), doc("a", labelled("face", "Ann", "p1"), said))
    async with engine.begin() as connection:
        await connection.execute(text("UPDATE item SET needs_embedding = false"))

    assert await index.upsert_people(source_id, [PersonDoc(external_id="p1", name="Ann")]) == 0
    assert await index.upsert_people(source_id, [PersonDoc(external_id="p1", name="Anne")]) == 1

    items = await rows(
        engine,
        "SELECT kind, label, speaker, needs_embedding FROM item WHERE person_id IS NOT NULL "
        "ORDER BY kind",
    )
    assert items == [("face", "Anne", "Anne", True), ("transcript", None, "Anne", True)]


async def test_a_label_is_embedded_and_a_changed_one_again(
    index: writer.PostgresIndexWriter,
) -> None:
    source_id = await source(index)
    await index.upsert_people(source_id, [PersonDoc(external_id="p1", name="Ann")])
    await index.save_asset(source_id, ref("a"), doc("a", labelled("face", "Ann", "p1"), title=""))
    first = await index.pending_embeddings(10)
    assert [p.text for p in first] == ["Ann"]  # once, though the speaker is Ann too
    await index.save_embeddings(
        model="m", revision="r", dim=384, vectors=[(first[0].item_id, [1.0] + [0.0] * 383)]
    )

    await index.save_asset(source_id, ref("a", "2"), doc("a", labelled("face", "Bo"), title=""))

    assert [p.text for p in await index.pending_embeddings(10)] == ["Bo"]


async def test_a_track_the_asset_no_longer_has_is_deleted(
    index: writer.PostgresIndexWriter, engine: AsyncEngine
) -> None:
    source_id = await source(index)
    both = doc("a", track("transcript", "one"), labelled("event", "Bark"))
    await index.save_asset(source_id, ref("a"), both)

    await index.save_asset(source_id, ref("a", "2"), doc("a", track("transcript", "one")))

    assert await rows(engine, "SELECT kind FROM track ORDER BY kind") == [
        ("title",),
        ("transcript",),
    ]
    assert len(await rows(engine, "SELECT 1 FROM item")) == 2
    assert await rows(engine, "SELECT item_count FROM source") == [(2,)]


async def test_an_asset_with_empty_tracks_is_stored(
    index: writer.PostgresIndexWriter, engine: AsyncEngine
) -> None:
    source_id = await source(index)
    empty = doc("a", track("transcript"), track("summary"), title="")

    await index.save_asset(source_id, ref("a"), empty)

    assert await index.fingerprints(source_id, ["a"]) == {"a": "1"}
    assert await rows(engine, "SELECT asset_count, item_count FROM source") == [(1, 0)]


async def test_the_stalest_assets_come_back_as_references(
    index: writer.PostgresIndexWriter,
) -> None:
    source_id = await source(index)
    for external_id in ("a", "b", "c"):
        await index.save_asset(source_id, ref(external_id, "f", "2026"), doc(external_id))

    assert await index.stalest(source_id, 2) == [ref("a", "f", "2026"), ref("b", "f", "2026")]


async def test_unseen_assets_are_deleted_but_not_those_of_skipped_groups(
    index: writer.PostgresIndexWriter, engine: AsyncEngine
) -> None:
    source_id = await source(index)
    for external_id, group in (("a", ""), ("b", ""), ("c", "2025")):
        await index.save_asset(source_id, ref(external_id, group=group), doc(external_id))

    deleted = await index.delete_unseen(
        source_id, seen={"a"}, skipped_groups={"2025"}, max_fraction=0.5
    )

    assert deleted == 1
    assert await rows(engine, "SELECT external_id FROM asset ORDER BY id") == [("a",), ("c",)]
    assert await rows(engine, "SELECT asset_count, item_count FROM source") == [(2, 2)]


async def assets(index: writer.PostgresIndexWriter, source_id: int, count: int) -> None:
    for n in range(count):
        await index.save_asset(source_id, ref(f"e{n}"), doc(f"e{n}"))


async def test_folded_assets_are_deleted_without_tripping_the_guard(
    index: writer.PostgresIndexWriter, engine: AsyncEngine
) -> None:
    source_id = await source(index)
    await assets(index, source_id, 10)

    deleted = await index.delete_unseen(
        source_id,
        seen={"e0"},
        skipped_groups=(),
        max_fraction=0.2,
        accounted={f"e{n}" for n in range(1, 10)},
    )

    assert deleted == 9
    assert await rows(engine, "SELECT external_id FROM asset") == [("e0",)]


# 5: one past the floor. 100: a producer that suddenly lists nothing.
@pytest.mark.parametrize(("stored", "listed"), [(5, {"e0"}), (100, set())])
async def test_the_delete_guard_deletes_nothing(
    index: writer.PostgresIndexWriter, engine: AsyncEngine, stored: int, listed: set[str]
) -> None:
    source_id = await source(index)
    await assets(index, source_id, stored)

    with pytest.raises(DeleteGuardError):
        await index.delete_unseen(source_id, seen=listed, skipped_groups=(), max_fraction=0.2)

    assert len(await rows(engine, "SELECT 1 FROM asset")) == stored


# 2 of 4 is past the fraction only; 3 of 4 is exactly the floor.
@pytest.mark.parametrize(("listed", "gone"), [({"e0", "e1", "e2"}, 1), ({"e0"}, 3)])
async def test_a_small_source_deletes_up_to_the_floor(
    index: writer.PostgresIndexWriter, listed: set[str], gone: int
) -> None:
    source_id = await source(index)
    await assets(index, source_id, 4)

    deleted = await index.delete_unseen(source_id, seen=listed, skipped_groups=(), max_fraction=0.2)

    assert deleted == gone


# --- embeddings -------------------------------------------------------------------------------


async def test_vectors_clear_the_mark_and_survive_a_vanished_item(
    index: writer.PostgresIndexWriter, engine: AsyncEngine
) -> None:
    source_id = await source(index)
    await index.save_asset(source_id, ref("a"), doc("a", track("transcript", "hello")))
    pending = await index.pending_embeddings(10)
    assert sorted(p.text for p in pending) == ["A title", "hello"]

    vectors = [(p.item_id, [1.0] + [0.0] * 383) for p in pending]
    for _ in range(2):
        await index.save_embeddings(
            model="m", revision="r", dim=384, vectors=[*vectors, (10**12, vectors[0][1])]
        )

    assert await index.pending_embeddings(10) == []
    assert len(await rows(engine, "SELECT 1 FROM item_embedding")) == 2
    assert await rows(engine, "SELECT last_value FROM embed_model_id_seq") == [(1,)]


async def embed_all(index: writer.PostgresIndexWriter, revision: str) -> int:
    pending = await index.pending_embeddings(100)
    vectors = [(p.item_id, [1.0] + [0.0] * 383) for p in pending]
    await index.save_embeddings(model="m", revision=revision, dim=384, vectors=vectors)
    return len(pending)


async def test_a_new_revision_marks_old_vectors_which_stay_until_replaced(
    index: writer.PostgresIndexWriter, engine: AsyncEngine
) -> None:
    source_id = await source(index)
    await index.save_asset(source_id, ref("a"), doc("a", track("transcript", "x", "y", "z")))
    assert await embed_all(index, "r1") == 4
    assert not await index.has_outdated_vectors(model="m", revision="r1")
    assert await index.has_outdated_vectors(model="m", revision="r2")

    assert await index.mark_outdated_vectors(model="m", revision="r2", batch=3) == 4
    assert await index.mark_outdated_vectors(model="m", revision="r2", batch=3) == 0

    assert len(await rows(engine, "SELECT 1 FROM item_embedding")) == 4
    assert await embed_all(index, "r2") == 4
    assert await index.mark_outdated_vectors(model="m", revision="r2", batch=3) == 0
    assert await rows(engine, "SELECT name, revision FROM embed_model") == [("m@r2", "r2")]
    assert not await index.has_outdated_vectors(model="m", revision="r2")


# --- query plans --------------------------------------------------------------------------------

SEED = f"""
INSERT INTO source (producer_id, account)
SELECT 1, 's' || n FROM generate_series(1, {SEEDED_SOURCES}) n;
INSERT INTO person (source_id, external_id, name)
SELECT (SELECT min(id) FROM source), 'p' || n, 'name' FROM generate_series(1, 2000) n;
INSERT INTO asset (source_id, external_id, kind, fingerprint, synced_at)
SELECT (SELECT min(id) FROM source) + n % {SEEDED_SOURCES}, 'e' || n, 'audio', '1',
       now() - make_interval(secs => n)
FROM generate_series(1, {SEEDED_ASSETS}) n;
INSERT INTO track (asset_id, kind, fingerprint) SELECT id, 'transcript', '1' FROM asset;
INSERT INTO item (track_id, asset_id, kind, start_s, end_s, text, person_id, needs_embedding)
SELECT t.id, t.asset_id, 'transcript', n, n + 1, 'words ' || t.id || ' ' || n,
       CASE WHEN n = 1 AND t.id % 10 = 0
            THEN (SELECT min(id) FROM person) + t.id % 2000 END,
       t.id % 200 = 0
FROM track t, generate_series(1, {ITEMS_PER_ASSET}) n;
INSERT INTO embed_model (name, revision, dim) VALUES ('m@r', 'r', 384);
INSERT INTO item_embedding (item_id, model_id, embedding)
SELECT i.id, m.id, ('[1' || repeat(',0', 383) || ']')::vector
FROM item i, embed_model m WHERE i.id % 10 = 0;
INSERT INTO embed_model (name, revision, dim)
SELECT 'old@' || n, 'r', 384 FROM generate_series(1, 20) n;
INSERT INTO sync_run (source_id, started_at, finished_at, status)
SELECT (SELECT min(id) FROM source) + n % {SEEDED_SOURCES}, now() - make_interval(mins => n),
       now(), 'ok'
FROM generate_series(1, {SEEDED_RUNS}) n;
ANALYZE producer, source, person, asset, track, item, embed_model, item_embedding, sync_run;
"""

LARGE_TABLES = {"asset", "track", "item", "item_embedding", "sync_run"}


def nodes(plan: dict[str, Any]) -> list[dict[str, Any]]:
    return [plan] + [node for child in plan.get("Plans", []) for node in nodes(child)]


async def explain(
    engine: AsyncEngine, statement: Any, *, seqscan: bool = True
) -> list[dict[str, Any]]:
    compiled = statement.compile(dialect=engine.dialect)
    async with engine.connect() as connection:
        if not seqscan:
            await connection.exec_driver_sql("SET LOCAL enable_seqscan = off")
        result = await connection.exec_driver_sql(
            f"EXPLAIN (FORMAT JSON) {compiled}", compiled.construct_params()
        )
        return nodes(result.scalar_one()[0]["Plan"])


async def test_each_query_names_its_index_and_scans_no_large_table(engine: AsyncEngine) -> None:
    async with engine.begin() as connection:
        for seed in SEED.split(";"):
            if seed.strip():
                await connection.exec_driver_sql(seed.replace("%", "%%"))
    ((source_id, person_external),) = await rows(
        engine, "SELECT min(source_id), min(external_id) FROM person"
    )
    ((asset_id,),) = await rows(engine, "SELECT min(id) FROM asset")
    expected = [
        (
            "uq_asset_source_id_external_id",
            writer.fingerprints_statement(source_id, ["e10", "e20"]),
        ),
        ("uq_asset_source_id_external_id", writer.asset_id_statement(source_id, "e10")),
        ("uq_person_source_id_external_id", writer.people_statement(source_id, [person_external])),
        ("uq_track_asset_id_kind_model", writer.tracks_statement(asset_id)),
        ("pk_track", writer.delete_tracks_statement([10, 20])),
        ("ix_item_track_id", writer.track_item_count_statement([10, 20])),
        ("ix_asset_source_id_synced_at", writer.stalest_statement(source_id, 25)),
        ("pk_asset", writer.delete_assets_statement([asset_id, asset_id + 1])),
        ("ix_item_needs_embedding", writer.pending_statement(256)),
        ("ix_item_asset_id_start_s", writer.item_count_statement([asset_id, asset_id + 1])),
        ("ix_item_person_id", writer.relabel_statement(source_id, [person_external])),
        ("pk_item_embedding", writer.vector_page_statement(100_000, 500)),
        ("pk_item", writer.remark_statement([10, 20, 30])),
        ("pk_item", writer.lock_items_statement([10, 20, 30])),
        ("pk_item", writer.clear_marks_statement([10, 20, 30])),
        ("ix_sync_run_source_id_started_at", writer.prune_statement(69)),
    ]
    # Tables of a few rows, which the planner rightly reads whole. With sequential scans off the
    # plan shows the index that serves the query
    # (https://www.postgresql.org/docs/18/indexes-examine.html).
    few_rows = [
        ("uq_source_producer_id_account", writer.source_statement("opentranscribe", "s1")),
        ("uq_producer_key", writer.new_source_statement("openaudio", "new")),
        ("pk_source", writer.take_lease_statement(source_id, "a", 60)),
        ("pk_source", writer.run_state_statement(source_id)),
        ("pk_source", writer.source_update_statement(source_id, {"failures": 1})),
        ("uq_embed_model_name", writer.model_key_statement("m@r")),
        ("pk_embed_model", writer.delete_models_statement([2, 3])),
    ]
    whole_source = [
        writer.doomed_statement(source_id, ["e10"], []),
        writer.asset_count_statement(source_id),
    ]

    for seqscan, cases in ((True, expected), (False, few_rows)):
        for name, statement in cases:
            plan = await explain(engine, statement, seqscan=seqscan)
            assert name in {node.get("Index Name") for node in plan}, f"{name}: {plan}"
            assert_no_large_seq_scan(plan)
    for statement in whole_source:
        assert_no_large_seq_scan(await explain(engine, statement))


def assert_no_large_seq_scan(plan: list[dict[str, Any]]) -> None:
    scanned = {n.get("Relation Name") for n in plan if n["Node Type"] == "Seq Scan"}
    assert not scanned & LARGE_TABLES, plan
