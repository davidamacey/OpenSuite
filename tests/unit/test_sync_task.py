"""One synchronisation pass, the embedding task and the Celery wiring, with fakes for all I/O."""

from __future__ import annotations

import os
import subprocess
from collections.abc import AsyncIterator, Callable, Collection, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, ClassVar, cast

import numpy as np
import pytest
from celery.schedules import crontab

from opensuite.portal.embed import fastembed_embedder
from opensuite.portal.index import DeleteGuardError, PassResult, PendingText, SourceCursor
from opensuite.portal.producers.base import (
    AssetSkipped,
    ProducerAdapter,
    ProducerAuthFailed,
    ProducerNotFound,
    ProducerRateLimited,
    ProducerShapeError,
    ProducerUnavailable,
)
from opensuite.portal.producers.models import (
    AssetDoc,
    AssetRef,
    FoldedRef,
    GroupRef,
    PersonDoc,
    ProducerKey,
    RemovedRef,
)
from opensuite.portal.settings import PortalSettings
from opensuite.portal.sync import EMBED_QUEUE, SYNC_QUEUE, tasks
from opensuite.portal.sync.backoff import backoff_seconds
from opensuite.portal.sync.celery_app import app

ROOT = Path(__file__).resolve().parents[2]
FETCH_SCRIPT = ROOT / "scripts" / "fetch_embed_model.sh"


def ref(external_id: str, fingerprint: str = "1", group: str = "") -> AssetRef:
    return AssetRef(external_id=external_id, kind="audio", fingerprint=fingerprint, group=group)


class FakeAdapter:
    key: ProducerKey = "openaudio"
    account = ""

    def __init__(
        self,
        listed: Sequence[AssetRef | GroupRef | FoldedRef | RemovedRef] = (),
        *,
        failures: Mapping[str, Exception] | None = None,
        enumeration_error: Exception | None = None,
        people: Sequence[PersonDoc] = (),
    ) -> None:
        self.listed = listed
        self.failures = dict(failures or {})
        self.enumeration_error = enumeration_error
        self.named = people
        self.fetched: list[str] = []
        self.known_groups: Mapping[str, int] | None = None

    async def enumerate(
        self, known_groups: Mapping[str, int]
    ) -> AsyncIterator[AssetRef | GroupRef | FoldedRef | RemovedRef]:
        self.known_groups = dict(known_groups)
        for entry in self.listed:
            yield entry
        if self.enumeration_error:
            raise self.enumeration_error

    async def fetch(self, ref: AssetRef) -> AssetDoc:
        self.fetched.append(ref.external_id)
        if error := self.failures.get(ref.external_id):
            raise error
        return AssetDoc(external_id=ref.external_id, kind=ref.kind)

    async def people(self) -> AsyncIterator[PersonDoc]:
        for person in self.named:
            yield person


@dataclass
class FakeWriter:
    stored: Mapping[str, str] = field(default_factory=dict)
    cursor: SourceCursor = field(default_factory=lambda: SourceCursor(1, None))
    lease: bool = True
    stale: Sequence[AssetRef] = ()
    guard: bool = False
    pending: Sequence[PendingText] = ()
    outdated: Sequence[PendingText] = ()  # embedded by another model; pending once marked
    marked_for: list[tuple[str, str, int]] = field(default_factory=list)
    saved: list[str] = field(default_factory=list)
    finished: list[PassResult] = field(default_factory=list)
    deletes: list[tuple[set[str], set[str]]] = field(default_factory=list)
    accounted: list[set[str]] = field(default_factory=list)
    fingerprint_reads: list[int] = field(default_factory=list)
    people_batches: list[int] = field(default_factory=list)
    vectors: list[tuple[str, str, int, list[tuple[int, list[float]]]]] = field(default_factory=list)
    calls: list[str] = field(default_factory=list)

    async def ensure_source(self, producer: ProducerKey, account: str) -> SourceCursor:
        return self.cursor

    async def take_lease(self, source_id: int, owner: str, ttl_s: int) -> bool:
        return self.lease

    async def finish_pass(
        self, source_id: int, owner: str, result: PassResult, *, backoff_cap_s: float
    ) -> None:
        self.finished.append(result)

    async def upsert_people(self, source_id: int, people: Sequence[PersonDoc]) -> int:
        self.calls.append("people")
        self.people_batches.append(len(people))
        return 0

    async def fingerprints(self, source_id: int, external_ids: Sequence[str]) -> dict[str, str]:
        self.fingerprint_reads.append(len(external_ids))
        return {key: self.stored[key] for key in external_ids if key in self.stored}

    async def save_asset(self, source_id: int, ref: AssetRef, doc: AssetDoc) -> None:
        self.calls.append("save")
        self.saved.append(ref.external_id)

    async def stalest(self, source_id: int, limit: int) -> list[AssetRef]:
        return list(self.stale[:limit])

    async def delete_unseen(
        self,
        source_id: int,
        *,
        seen: Collection[str],
        skipped_groups: Collection[str],
        max_fraction: float,
        accounted: Collection[str] = (),
    ) -> int:
        self.accounted.append(set(accounted))
        self.deletes.append((set(seen), set(skipped_groups)))
        if self.guard:
            raise DeleteGuardError
        return 3

    async def pending_embeddings(self, limit: int) -> list[PendingText]:
        return list(self.pending[:limit])

    async def save_embeddings(
        self, *, model: str, revision: str, dim: int, vectors: Sequence[tuple[int, list[float]]]
    ) -> None:
        self.vectors.append((model, revision, dim, list(vectors)))
        done = {item_id for item_id, _ in vectors}
        self.pending = [p for p in self.pending if p.item_id not in done]

    async def prune_runs(self, older_than_days: int) -> int:
        return 0

    async def has_outdated_vectors(self, *, model: str, revision: str) -> bool:
        return bool(self.outdated)

    async def mark_outdated_vectors(self, *, model: str, revision: str, batch: int) -> int:
        self.marked_for.append((model, revision, batch))
        marked = len(self.outdated)
        self.pending = [*self.pending, *self.outdated]
        self.outdated = ()
        return marked


class Clock:
    """Each reading is ``step`` seconds after the one before."""

    def __init__(self, step: float = 0.0) -> None:
        self.now = 0.0
        self.step = step

    def __call__(self) -> float:
        self.now += self.step
        return self.now


async def run(
    adapter: FakeAdapter, writer: FakeWriter, *, clock: Clock | None = None, **settings: Any
) -> PassResult | None:
    return await tasks.run_pass(
        cast(ProducerAdapter, adapter),  # the fake has the parts a pass uses
        writer,
        PortalSettings(**settings),
        owner="me",
        clock=clock or Clock(),
    )


# --- one pass -------------------------------------------------------------------------------


async def test_only_new_and_changed_assets_are_fetched() -> None:
    adapter = FakeAdapter([ref("new"), ref("changed", "2"), ref("same")])
    writer = FakeWriter(stored={"changed": "1", "same": "1"})

    result = await run(adapter, writer)

    assert adapter.fetched == ["new", "changed"]
    assert writer.saved == ["new", "changed"]
    assert result is not None
    assert (result.seen, result.changed, result.deleted, result.error_code) == (3, 2, 3, None)
    assert writer.finished == [result]


async def test_fingerprints_are_read_once_per_page_not_once_per_asset() -> None:
    adapter = FakeAdapter([ref(str(n)) for n in range(tasks.PAGE_SIZE * 2 + 5)])
    writer = FakeWriter()

    await run(adapter, writer)

    assert writer.fingerprint_reads == [tasks.PAGE_SIZE, tasks.PAGE_SIZE, 5]


async def test_people_are_stored_in_batches_before_any_asset() -> None:
    people = [PersonDoc(external_id=str(n), name="x") for n in range(tasks.PEOPLE_BATCH + 1)]
    writer = FakeWriter()

    await run(FakeAdapter([ref("a")], people=people), writer)

    assert writer.people_batches == [tasks.PEOPLE_BATCH, 1]
    assert writer.calls == ["people", "people", "save"]


async def test_a_source_that_is_leased_or_backing_off_is_left_alone() -> None:
    adapter = FakeAdapter([ref("a")])
    writer = FakeWriter(lease=False)

    assert await run(adapter, writer) is None
    assert adapter.known_groups is None
    assert writer.finished == []


async def test_deletes_get_everything_seen_and_the_skipped_groups() -> None:
    listed: list[AssetRef | GroupRef] = [
        GroupRef(name="2025", count=2, skipped=True),
        GroupRef(name="2026", count=1),
        ref("a", group="2026"),
    ]
    writer = FakeWriter()

    await run(FakeAdapter(listed), writer)

    assert writer.deletes == [({"a"}, {"2025"})]


async def test_what_is_folded_into_a_saved_asset_is_deleted_as_folded() -> None:
    writer = FakeWriter()

    listed: list[AssetRef | GroupRef | FoldedRef] = [
        ref("visit"),
        FoldedRef(external_id="event", into=("visit",)),
    ]

    await run(FakeAdapter(listed), writer)

    assert writer.deletes == [({"visit"}, set())]
    assert writer.accounted == [{"event"}]


async def test_what_the_producer_removed_is_deleted_without_counting_against_the_guard() -> None:
    listed: list[AssetRef | RemovedRef] = [ref("kept"), RemovedRef(external_id="narrowed")]
    writer = FakeWriter()

    result = await run(FakeAdapter(listed), writer)

    assert writer.deletes == [({"kept"}, set())]
    assert writer.accounted == [{"narrowed"}]
    assert result is not None
    assert result.seen == 1


async def test_what_is_folded_into_an_asset_that_could_not_be_read_is_kept() -> None:
    listed: list[AssetRef | GroupRef | FoldedRef] = [
        ref("broken"),
        ref("visit"),
        FoldedRef(external_id="kept", into=("visit", "broken")),
        FoldedRef(external_id="gone", into=("visit",)),
    ]
    writer = FakeWriter()

    with pytest.raises(ProducerShapeError):
        await run(FakeAdapter(listed, failures={"broken": ProducerShapeError("bad")}), writer)

    assert writer.deletes == [({"broken", "visit", "kept"}, set())]
    assert writer.accounted == [{"gone"}]


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (ProducerUnavailable(), "unavailable"),
        (ProducerRateLimited(30), "rate_limited"),
        (ProducerAuthFailed(), "auth_failed"),
        (ProducerShapeError(), "shape"),
        (ProducerNotFound(), "shape"),
        (RuntimeError("boom"), "internal"),
    ],
)
async def test_a_failed_enumeration_deletes_nothing_and_is_recorded(
    error: Exception, code: str
) -> None:
    writer = FakeWriter()

    with pytest.raises(type(error)):
        await run(FakeAdapter([ref("a")], enumeration_error=error), writer)

    assert writer.deletes == []
    assert [r.error_code for r in writer.finished] == [code]
    assert writer.finished[0].retry_after_s == (30 if code == "rate_limited" else None)


async def test_the_delete_guard_stops_the_pass_and_is_recorded() -> None:
    # A reader that lost its access must not go on to refetch what it can no longer see.
    adapter = FakeAdapter([], failures={"old": ProducerAuthFailed()})
    writer = FakeWriter(guard=True, stale=[ref("old")])

    result = await run(adapter, writer)

    assert result is not None
    assert (result.error_code, result.deleted) == ("delete_guard", 0)
    assert adapter.fetched == []


async def test_the_refresh_refetches_the_stalest_assets_once() -> None:
    adapter = FakeAdapter([ref("new")])
    writer = FakeWriter(stale=[ref("new"), ref("old1"), ref("old2"), ref("old3")])

    await run(adapter, writer, sync_refresh_per_pass=3)

    assert adapter.fetched == ["new", "old1", "old2"]


@pytest.mark.parametrize("error", [AssetSkipped(), ProducerNotFound()])
async def test_a_skipped_or_vanished_asset_does_not_fail_the_pass(error: Exception) -> None:
    writer = FakeWriter()

    result = await run(FakeAdapter([ref("a"), ref("b")], failures={"a": error}), writer)

    assert writer.saved == ["b"]
    assert result is not None
    assert result.error_code is None
    assert writer.deletes == [({"a", "b"}, set())]


@pytest.mark.parametrize(
    ("error", "code"), [(ProducerUnavailable(), "unavailable"), (ProducerShapeError(), "shape")]
)
async def test_one_bad_asset_does_not_stop_the_others_but_shows(
    error: Exception, code: str
) -> None:
    writer = FakeWriter()

    with pytest.raises(type(error)):
        await run(FakeAdapter([ref("a"), ref("bad"), ref("c")], failures={"bad": error}), writer)

    assert writer.saved == ["a", "c"]
    assert len(writer.deletes) == 1
    assert [r.error_code for r in writer.finished] == [code]


async def test_a_producer_that_fails_again_and_again_ends_the_pass() -> None:
    listed = [ref(str(n)) for n in range(10)]
    down = {r.external_id: ProducerUnavailable() for r in listed}
    adapter = FakeAdapter(listed, failures=down)
    writer = FakeWriter()

    with pytest.raises(ProducerUnavailable):
        await run(adapter, writer)

    assert len(adapter.fetched) == tasks.MAX_CONSECUTIVE_FAILURES
    assert writer.deletes == []


@pytest.mark.parametrize("error", [ProducerRateLimited(5), ProducerAuthFailed()])
async def test_a_refusal_ends_the_pass_at_once(error: Exception) -> None:
    adapter = FakeAdapter([ref("a"), ref("b")], failures={"a": error})

    with pytest.raises(type(error)):
        await run(adapter, FakeWriter())

    assert adapter.fetched == ["a"]


async def test_an_asset_still_processing_is_fetched_again_next_pass() -> None:
    writer = FakeWriter()

    await run(FakeAdapter([ref("a")], failures={"a": AssetSkipped()}), writer)
    later = FakeAdapter([ref("a")])
    await run(later, writer)

    assert later.fetched == ["a"]
    assert writer.saved == ["a"]


async def test_the_first_pass_is_full_and_stores_the_group_counts() -> None:
    adapter = FakeAdapter([GroupRef(name="2026", count=1), ref("a", group="2026")])
    writer = FakeWriter(cursor=SourceCursor(1, None, {"2026": 1}))

    result = await run(adapter, writer)

    assert adapter.known_groups == {}
    assert result is not None
    assert result.full
    assert result.groups == {"2026": 1}


async def test_a_pass_soon_after_a_full_one_uses_the_known_counts() -> None:
    adapter = FakeAdapter([GroupRef(name="2026", count=1, skipped=True)])
    recent = datetime.now(UTC) - timedelta(hours=1)
    writer = FakeWriter(cursor=SourceCursor(1, recent, {"2026": 1}))

    result = await run(adapter, writer)

    assert adapter.known_groups == {"2026": 1}
    assert result is not None
    assert not result.full


async def test_a_full_pass_is_due_again_after_the_interval() -> None:
    adapter = FakeAdapter([])
    old = datetime.now(UTC) - timedelta(days=2)

    await run(adapter, FakeWriter(cursor=SourceCursor(1, old, {"2026": 1})))

    assert adapter.known_groups == {}


async def test_a_group_with_a_skipped_asset_is_listed_again_next_time() -> None:
    listed: list[AssetRef | GroupRef] = [
        GroupRef(name="2025", count=1),
        ref("a", group="2025"),
        GroupRef(name="2026", count=1),
        ref("b", group="2026"),
    ]

    result = await run(FakeAdapter(listed, failures={"a": AssetSkipped()}), FakeWriter())

    assert result is not None
    assert result.groups == {"2026": 1}


async def test_a_pass_over_its_time_budget_stops_cleanly_without_deleting() -> None:
    adapter = FakeAdapter([GroupRef(name="2026", count=9), *(ref(str(n)) for n in range(9))])
    writer = FakeWriter(stale=[ref("old")])

    result = await run(adapter, writer, clock=Clock(step=tasks.PASS_BUDGET_S / 3))

    assert 0 < len(writer.saved) < 9
    assert writer.deletes == []
    assert result is not None
    assert (result.error_code, result.full, result.groups) == (None, False, {})


async def test_the_writer_gets_the_delete_floor_from_the_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert PortalSettings().sync_delete_floor == 3
    monkeypatch.setattr(tasks, "settings", PortalSettings(sync_delete_floor=7))

    async with tasks._index() as writer:  # connects only on first use
        assert writer.delete_floor == 7


# --- embedding ------------------------------------------------------------------------------


class FakeEmbedder:
    model_name = "test/model"
    revision = "abc"
    dim = 2

    def __init__(self) -> None:
        self.batches: list[list[str]] = []

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        self.batches.append(list(texts))
        return [[float(len(text)), 0.0] for text in texts]

    async def embed_query(self, text: str) -> list[float]:
        return [0.0, 0.0]


async def embed(
    writer: FakeWriter,
    load: Callable[[], FakeEmbedder],
    *,
    batch: int,
    clock: Clock | None = None,
) -> int:
    settings = PortalSettings(embed_model="test/model", embed_revision="abc", embed_batch=batch)
    return await tasks.run_embed(writer, load, settings, clock=clock or Clock())


async def test_pending_items_are_embedded_in_batches_until_none_is_left() -> None:
    writer = FakeWriter(pending=[PendingText(n, "x" * n) for n in (1, 2, 3)])
    embedder = FakeEmbedder()

    done = await embed(writer, lambda: embedder, batch=2)

    assert done == 3
    assert embedder.batches == [["x", "xx"], ["xxx"]]
    assert writer.vectors[0] == ("test/model", "abc", 2, [(1, [1.0, 0.0]), (2, [2.0, 0.0])])


async def test_the_model_is_not_loaded_when_nothing_is_pending() -> None:
    loaded: list[int] = []

    def load() -> FakeEmbedder:
        loaded.append(1)
        return FakeEmbedder()

    assert await embed(FakeWriter(), load, batch=2) == 0
    assert loaded == []


async def test_embedding_stops_at_its_time_budget() -> None:
    writer = FakeWriter(pending=[PendingText(n, "x") for n in range(10)])

    done = await embed(writer, FakeEmbedder, batch=1, clock=Clock(step=tasks.EMBED_BUDGET_S / 3))

    assert 0 < done < 10


async def test_vectors_of_another_model_are_marked_and_embedded_again() -> None:
    writer = FakeWriter(outdated=[PendingText(n, "x") for n in (1, 2, 3)])

    done = await embed(writer, FakeEmbedder, batch=2)

    assert writer.marked_for == [("test/model", "abc", tasks.MARK_BATCH)]
    assert done == 3
    assert [[item for item, _ in vectors] for *_, vectors in writer.vectors] == [[1, 2], [3]]


async def test_nothing_is_marked_when_the_new_model_cannot_be_loaded() -> None:
    writer = FakeWriter(outdated=[PendingText(1, "x")])

    def load() -> FakeEmbedder:
        raise FileNotFoundError("no weights")

    with pytest.raises(FileNotFoundError):
        await embed(writer, load, batch=2)

    assert writer.marked_for == []


@pytest.mark.parametrize(
    ("configured", "revision"), [("", fastembed_embedder.PINNED_REVISION), ("abc123", "abc123")]
)
async def test_the_task_compares_vectors_with_the_configured_model(
    monkeypatch: pytest.MonkeyPatch, configured: str, revision: str
) -> None:
    writer = FakeWriter(outdated=[PendingText(1, "x")])

    @asynccontextmanager
    async def index() -> AsyncIterator[FakeWriter]:
        yield writer

    monkeypatch.setattr(tasks, "settings", PortalSettings(embed_revision=configured))
    monkeypatch.setattr(tasks, "_index", index)
    monkeypatch.setattr(tasks, "_embedder", FakeEmbedder)

    await tasks._embed_pending()

    assert writer.marked_for == [("BAAI/bge-small-en-v1.5", revision, tasks.MARK_BATCH)]


class FakeTextEmbedding:
    made: ClassVar[list[dict[str, Any]]] = []
    calls: ClassVar[list[tuple[list[str], int]]] = []
    embedding_size = 2

    def __init__(self, **kwargs: Any) -> None:
        self.made.append(kwargs)

    def embed(self, documents: Sequence[str], batch_size: int) -> Any:
        self.calls.append((list(documents), batch_size))
        return (np.array([1.0, 0.0]) for _ in documents)


@pytest.fixture
def model_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    FakeTextEmbedding.made.clear()
    FakeTextEmbedding.calls.clear()
    monkeypatch.setattr(fastembed_embedder, "TextEmbedding", FakeTextEmbedding)
    monkeypatch.delenv("RAYON_NUM_THREADS", raising=False)
    path = tmp_path / "bge-small-en-v1.5" / fastembed_embedder.PINNED_REVISION
    path.mkdir(parents=True)
    return path


async def test_the_model_loads_from_the_local_folder_with_bounded_threads(model_dir: Path) -> None:
    settings = PortalSettings(models_dir=model_dir.parents[1], embed_threads=3, embed_batch=7)

    embedder = fastembed_embedder.create_embedder(settings)
    vectors = await embedder.embed_documents(["a", "b"])

    assert FakeTextEmbedding.made == [
        {
            "model_name": "BAAI/bge-small-en-v1.5",
            "specific_model_path": str(model_dir),
            "threads": 3,
            "providers": ["CPUExecutionProvider"],
            "local_files_only": True,
        }
    ]
    assert os.environ["RAYON_NUM_THREADS"] == "3"
    assert vectors == [[1.0, 0.0], [1.0, 0.0]]
    assert (embedder.revision, embedder.dim) == (fastembed_embedder.PINNED_REVISION, 2)
    assert FakeTextEmbedding.calls == [(["a", "b"], 7)]


async def test_a_query_gets_the_models_prefix(model_dir: Path) -> None:
    embedder = fastembed_embedder.create_embedder(PortalSettings(models_dir=model_dir.parents[1]))

    await embedder.embed_query("dogs barking")

    texts, _ = FakeTextEmbedding.calls[0]
    assert texts == ["Represent this sentence for searching relevant passages: dogs barking"]


def test_missing_weights_name_the_script_that_fetches_them(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="fetch_embed_model"):
        fastembed_embedder.create_embedder(PortalSettings(models_dir=tmp_path))


def test_the_script_fetches_the_revision_the_embedder_loads() -> None:
    script = FETCH_SCRIPT.read_text(encoding="utf-8")

    assert f'REVISION="{fastembed_embedder.PINNED_REVISION}"' in script


def test_the_script_refuses_a_file_that_is_not_the_published_one(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    curl = bin_dir / "curl"
    curl.write_text(
        '#!/bin/bash\nwhile (($#)); do [[ "$1" == -o ]] && echo tampered > "$2"; shift; done\n'
    )
    curl.chmod(0o755)
    models = tmp_path / "models"
    models.mkdir()
    env = os.environ | {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "OPENSUITE_MODELS_DIR": str(models),
    }

    done = subprocess.run(
        [str(FETCH_SCRIPT)], env=env, capture_output=True, text=True, check=False, timeout=30
    )

    assert done.returncode != 0
    assert "checksum mismatch" in done.stderr
    assert [p for p in models.rglob("*") if p.is_file()] == []


# --- Celery ---------------------------------------------------------------------------------


def test_the_worker_acknowledges_late_and_bounds_every_task() -> None:
    conf = app.conf

    assert conf.task_acks_late
    assert conf.worker_prefetch_multiplier == 1
    assert conf.task_time_limit == 1800
    assert tasks.PASS_BUDGET_S < conf.task_soft_time_limit < conf.task_time_limit
    assert conf.task_ignore_result
    assert conf.broker_transport_options["visibility_timeout"] > conf.task_time_limit


@pytest.mark.parametrize(
    ("task", "queue"),
    [
        (tasks.schedule_sync, SYNC_QUEUE),
        (tasks.sync_source, SYNC_QUEUE),
        (tasks.prune_runs, SYNC_QUEUE),
        (tasks.embed_pending, EMBED_QUEUE),
    ],
)
def test_each_task_goes_to_its_queue(task: Any, queue: str) -> None:
    assert app.amqp.router.route({}, task.name)["queue"].name == queue


def test_beat_schedules_each_job_and_drops_ticks_nobody_took() -> None:
    entries = {entry["task"]: entry for entry in app.conf.beat_schedule.values()}

    assert entries[tasks.schedule_sync.name]["schedule"] == 120
    assert entries[tasks.schedule_sync.name]["options"] == {"expires": 120}
    assert entries[tasks.embed_pending.name]["schedule"] == 30
    assert entries[tasks.embed_pending.name]["options"] == {"expires": 30}
    assert entries[tasks.prune_runs.name]["schedule"] == crontab(hour=3, minute=30)


def raising(error: Exception) -> Any:
    async def fail(*_: object) -> None:
        raise error

    return fail


class Retried(Exception):
    pass


def retry_of(monkeypatch: pytest.MonkeyPatch, error: Exception, *, retries: int) -> dict[str, Any]:
    """What ``sync_source`` asks Celery for when a pass raises ``error``."""
    asked: dict[str, Any] = {}

    def retry(**kwargs: Any) -> Exception:
        asked.update(kwargs)
        return Retried()

    monkeypatch.setattr(tasks, "_sync_source", raising(error))
    monkeypatch.setattr(tasks.sync_source, "retry", retry)
    tasks.sync_source.push_request(retries=retries)
    try:
        with pytest.raises(Retried):
            tasks.sync_source.run("openaudio", "")
    finally:
        tasks.sync_source.pop_request()
    return asked


@pytest.mark.parametrize("retries", [0, 1, 2, 7])
def test_an_unavailable_producer_is_retried_when_its_backoff_ends(
    monkeypatch: pytest.MonkeyPatch, retries: int
) -> None:
    asked = retry_of(monkeypatch, ProducerUnavailable(), retries=retries)

    cap = PortalSettings().sync_backoff_max_s
    assert asked["countdown"] == backoff_seconds(retries + 1, cap_s=cap)
    assert tasks.sync_source.max_retries == 8


@pytest.mark.parametrize(("wait", "countdown"), [(42.0, 42.0), (86_400.0, 900)])
def test_a_rate_limit_is_retried_after_the_time_asked_within_the_cap(
    monkeypatch: pytest.MonkeyPatch, wait: float, countdown: float
) -> None:
    asked = retry_of(monkeypatch, ProducerRateLimited(wait), retries=0)

    assert asked["countdown"] == countdown


@pytest.mark.parametrize("error", [ProducerAuthFailed(), ProducerShapeError()])
def test_a_refused_credential_or_a_changed_api_is_not_retried(
    monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    retried: list[object] = []
    monkeypatch.setattr(tasks, "_sync_source", raising(error))
    monkeypatch.setattr(tasks.sync_source, "retry", lambda **kw: retried.append(kw))

    with pytest.raises(type(error)):
        tasks.sync_source.run("openaudio", "")

    assert retried == []


class Account:
    def __init__(self, key: str, account: str) -> None:
        self.key = key
        self.account = account
        self.closed = False

    async def aclose(self) -> None:
        self.closed = True


@pytest.mark.usefixtures("fake_redis")
def test_every_account_gets_its_own_pass_and_one_broken_producer_blocks_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    made = [Account("openprocessor", "mum"), Account("openprocessor", "dad")]

    def build(settings: PortalSettings) -> list[Account]:
        if settings.enabled_producers == ("opentranscribe",):
            raise ValueError("secret ot_password is not set")
        return made if settings.enabled_producers == ("openprocessor",) else []

    sent: list[tuple[tuple[str, str], int]] = []
    monkeypatch.setattr(tasks, "build_adapters", build)
    monkeypatch.setattr(
        tasks.sync_source, "apply_async", lambda args, expires: sent.append((args, expires))
    )

    tasks.schedule_sync.run()

    assert sent == [(("openprocessor", "mum"), 120), (("openprocessor", "dad"), 120)]
    assert all(a.closed for a in made)


class FakeLock:
    def __init__(self, free: bool) -> None:
        self.free = free
        self.released = False

    def acquire(self) -> bool:
        return self.free

    def release(self) -> None:
        self.released = True


@pytest.mark.parametrize("free", [True, False])
def test_only_one_embedding_task_runs_at_a_time(
    monkeypatch: pytest.MonkeyPatch, free: bool
) -> None:
    lock = FakeLock(free)
    ran: list[int] = []

    async def embed() -> None:
        ran.append(1)

    monkeypatch.setattr(tasks, "_embed_lock", lambda: lock)
    monkeypatch.setattr(tasks, "_embed_pending", embed)

    tasks.embed_pending.run()

    assert ran == ([1] if free else [])
    assert lock.released == free
