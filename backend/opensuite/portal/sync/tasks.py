"""The Celery tasks, and what one pass over a source does.

A pass takes the source's lease, stores people, lists every asset and fetches the new and changed
ones, deletes what is gone, then refetches the assets fetched longest ago. It stops cleanly at
``PASS_BUDGET_S``: what it saved stays, nothing is deleted, and the next pass goes on.

The time a failed source is closed to beat (``source.next_attempt_at``) equals the countdown of
the task's retry, so the retry finds it open; jitter would wake it too early.

When the configured embedding model or revision changes, the embedding task marks the items whose
vectors another model made; they are then embedded like any pending item, and the old vectors stay
until replaced.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import cache
from typing import Any, Protocol
from uuid import uuid4

from celery import Task
from redis import Redis
from redis.lock import Lock

from ..db.session import create_engine, session_factory
from ..embed import Embedder, load_embedder
from ..embed.fastembed_embedder import configured_revision
from ..index import DeleteGuardError, IndexWriter, PassResult, SourceCursor, SyncErrorCode
from ..index.vector_index import Resize, Sizing, resize
from ..index.writer import PostgresIndexWriter
from ..producers.base import (
    AssetSkipped,
    ProducerAdapter,
    ProducerAuthFailed,
    ProducerError,
    ProducerNotFound,
    ProducerRateLimited,
    ProducerShapeError,
    ProducerUnavailable,
)
from ..producers.models import (
    AssetRef,
    FoldedRef,
    GroupRef,
    PersonDoc,
    ProducerKey,
    RemovedRef,
)
from ..producers.registry import build_adapters
from ..settings import PortalSettings
from .backoff import BACKOFF_BASE_S
from .celery_app import (
    EMBED_TASK,
    PRUNE_TASK,
    SCHEDULE_TASK,
    SOURCE_TASK,
    TIME_LIMIT_S,
    VECTOR_INDEX_SOFT_TIME_LIMIT_S,
    VECTOR_INDEX_TASK,
    VECTOR_INDEX_TIME_LIMIT_S,
    app,
    settings,
)
from .planner import plan_page

PAGE_SIZE = 200
PEOPLE_BATCH = 500
MAX_CONSECUTIVE_FAILURES = 3
MAX_RETRIES = 8
PASS_BUDGET_S = 1500
EMBED_BUDGET_S = 600
MARK_BATCH = 5000  # vectors read per transaction after a change of model
LEASE_TTL_S = TIME_LIMIT_S + 60  # frees a source whose worker was killed
RUNS_KEPT_DAYS = 30
STATEMENT_TIMEOUT_MS = 60_000
EMBED_LOCK = "opensuite:embed-lock"
# Stamped by each scheduled pass; the scheduler container's health check reads it (beat_health).
BEAT_HEARTBEAT = "opensuite:beat-heartbeat"
REDIS_TIMEOUT_S = 5

log = logging.getLogger(__name__)
Clock = Callable[[], float]


class EmbedStore(IndexWriter, Protocol):
    """The writer as the embedding task needs it: it also finds vectors of another model."""

    async def has_outdated_vectors(self, *, model: str, revision: str) -> bool: ...

    async def mark_outdated_vectors(self, *, model: str, revision: str, batch: int) -> int: ...


@dataclass
class _Pass:
    """The state of one pass."""

    adapter: ProducerAdapter
    writer: IndexWriter
    source_id: int
    full: bool
    clock: Clock
    deadline: float
    started_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    seen: set[str] = field(default_factory=set)
    fetched: set[str] = field(default_factory=set)
    failed: set[str] = field(default_factory=set)  # listed, but not saved as it now is
    folded: list[FoldedRef] = field(default_factory=list)
    removed: set[str] = field(default_factory=set)  # the producer says these are gone
    groups: dict[str, int] = field(default_factory=dict)
    skipped_groups: set[str] = field(default_factory=set)
    held_groups: set[str] = field(default_factory=set)  # an asset in them is still to be fetched
    changed: int = 0
    deleted: int = 0
    failure_streak: int = 0
    bad_asset: ProducerError | None = None
    guarded: bool = False
    partial: bool = False

    def out_of_time(self) -> bool:
        self.partial = self.partial or self.clock() >= self.deadline
        return self.partial

    def result(self, code: SyncErrorCode | None, retry_after_s: float | None = None) -> PassResult:
        groups = {
            name: count for name, count in self.groups.items() if name not in self.held_groups
        }
        return PassResult(
            started_at=self.started_at,
            seen=len(self.seen),
            changed=self.changed,
            deleted=self.deleted,
            full=self.full and not self.partial,
            groups={} if self.partial else groups,
            error_code=code,
            retry_after_s=retry_after_s,
        )


def _error_code(error: Exception) -> SyncErrorCode:
    match error:
        case ProducerRateLimited():
            return "rate_limited"
        case ProducerUnavailable():
            return "unavailable"
        case ProducerAuthFailed():
            return "auth_failed"
        case ProducerShapeError() | ProducerNotFound():
            return "shape"
        case _:
            return "internal"


async def _store_people(state: _Pass) -> None:
    batch: list[PersonDoc] = []
    async for person in state.adapter.people():
        batch.append(person)
        if len(batch) == PEOPLE_BATCH:
            await state.writer.upsert_people(state.source_id, batch)
            batch = []
    if batch:
        await state.writer.upsert_people(state.source_id, batch)


async def _fetch_and_save(state: _Pass, ref: AssetRef) -> bool:
    """False when the asset was left for later.

    One asset that cannot be read does not stop the others; several in a row end the pass. A
    refused credential or a rate limit is not about one asset and ends it at once.
    """
    state.fetched.add(ref.external_id)
    try:
        doc = await state.adapter.fetch(ref)
    except (AssetSkipped, ProducerNotFound):
        state.failed.add(ref.external_id)
        state.held_groups.add(ref.group)
        return False
    except (ProducerUnavailable, ProducerShapeError) as error:
        state.failure_streak += 1
        if state.failure_streak >= MAX_CONSECUTIVE_FAILURES:
            raise
        state.failed.add(ref.external_id)
        state.held_groups.add(ref.group)
        state.bad_asset = state.bad_asset or error
        return False
    state.failure_streak = 0
    await state.writer.save_asset(state.source_id, ref, doc)
    return True


async def _sync_page(state: _Pass, refs: Sequence[AssetRef]) -> None:
    stored = await state.writer.fingerprints(state.source_id, [ref.external_id for ref in refs])
    plan = plan_page(refs, stored)
    for ref in (*plan.new, *plan.changed):
        if state.out_of_time():
            return
        if await _fetch_and_save(state, ref):
            state.changed += 1


async def _sync_listing(state: _Pass, known_groups: Mapping[str, int]) -> None:
    page: list[AssetRef] = []
    async for entry in state.adapter.enumerate(known_groups):
        if isinstance(entry, GroupRef):
            state.groups[entry.name] = entry.count
            if entry.skipped:
                state.skipped_groups.add(entry.name)
            continue
        if isinstance(entry, FoldedRef):
            state.folded.append(entry)
            continue
        if isinstance(entry, RemovedRef):
            state.removed.add(entry.external_id)
            continue
        state.seen.add(entry.external_id)
        page.append(entry)
        if len(page) == PAGE_SIZE:
            await _sync_page(state, page)
            page = []
            if state.out_of_time():
                return
    if page:
        await _sync_page(state, page)


async def _refresh(state: _Pass, limit: int) -> None:
    """Refetch what was fetched longest ago: it catches edits no fingerprint shows."""
    for ref in await state.writer.stalest(state.source_id, limit):
        if ref.external_id in state.fetched:
            continue
        if state.out_of_time():
            return
        await _fetch_and_save(state, ref)


async def _sync(state: _Pass, known_groups: Mapping[str, int], settings: PortalSettings) -> None:
    await _store_people(state)
    await _sync_listing(state, known_groups)
    if state.partial:
        return  # the listing may be incomplete: nothing can be called deleted
    # What is folded into an asset that was not saved stays until that asset says it.
    kept = {f.external_id for f in state.folded if state.failed.intersection(f.into)}
    gone = {f.external_id for f in state.folded} - kept
    try:
        state.deleted = await state.writer.delete_unseen(
            state.source_id,
            seen=state.seen | kept,
            accounted=gone | state.removed,
            skipped_groups=state.skipped_groups,
            max_fraction=settings.sync_max_delete_fraction,
        )
    except DeleteGuardError as error:
        log.warning("source %s: delete guard: %s", state.source_id, error)
        state.guarded = True
        return
    await _refresh(state, settings.sync_refresh_per_pass)


def _full_pass_due(cursor: SourceCursor, every_s: int) -> bool:
    return cursor.last_full_at is None or (
        datetime.now(UTC) - cursor.last_full_at >= timedelta(seconds=every_s)
    )


async def run_pass(
    adapter: ProducerAdapter,
    writer: IndexWriter,
    settings: PortalSettings,
    *,
    owner: str,
    clock: Clock = time.monotonic,
) -> PassResult | None:
    """One pass over the adapter's source; None when it is leased or backing off.

    Raises:
        ProducerError: the pass, or an asset in it, failed; the run is already recorded.
    """
    cursor = await writer.ensure_source(adapter.key, adapter.account)
    if not await writer.take_lease(cursor.source_id, owner, LEASE_TTL_S):
        return None
    state = _Pass(
        adapter,
        writer,
        cursor.source_id,
        full=_full_pass_due(cursor, settings.sync_full_every_s),
        clock=clock,
        deadline=clock() + PASS_BUDGET_S,
    )

    async def finish(code: SyncErrorCode | None, retry_after: float | None = None) -> PassResult:
        result = state.result(code, retry_after)
        await writer.finish_pass(
            state.source_id, owner, result, backoff_cap_s=settings.sync_backoff_max_s
        )
        log.info(
            "%s source %s: seen %d, changed %d, deleted %d, %s",
            adapter.key,
            state.source_id,
            result.seen,
            result.changed,
            result.deleted,
            code or "ok",
        )
        return result

    try:
        await _sync(state, {} if state.full else cursor.groups, settings)
    except Exception as error:
        retry_after = error.retry_after if isinstance(error, ProducerRateLimited) else None
        await finish(_error_code(error), retry_after)
        raise
    if state.bad_asset:
        await finish(_error_code(state.bad_asset))
        raise state.bad_asset
    return await finish("delete_guard" if state.guarded else None)


async def run_embed(
    writer: EmbedStore,
    load: Callable[[], Embedder],
    settings: PortalSettings,
    *,
    clock: Clock = time.monotonic,
) -> int:
    """Embed pending items batch by batch within the time budget; returns how many."""
    deadline = clock() + EMBED_BUDGET_S
    model, revision = settings.embed_model, configured_revision(settings)
    batch = settings.embed_batch
    if await writer.has_outdated_vectors(model=model, revision=revision):
        load()  # nothing is marked unless the new model is there to redo it
        marked = await writer.mark_outdated_vectors(
            model=model, revision=revision, batch=MARK_BATCH
        )
        if marked:
            log.info("%d vectors of another model marked for embedding", marked)
    pending = await writer.pending_embeddings(batch)
    if not pending:
        return 0
    embedder = load()
    done = 0
    while pending:
        vectors = await embedder.embed_documents([item.text for item in pending])
        await writer.save_embeddings(
            model=embedder.model_name,
            revision=embedder.revision,
            dim=embedder.dim,
            vectors=[(item.item_id, v) for item, v in zip(pending, vectors, strict=True)],
        )
        done += len(pending)
        if clock() >= deadline:
            break
        pending = await writer.pending_embeddings(batch)
    return done


# --- what the tasks hold -------------------------------------------------------------------------


@asynccontextmanager
async def _index() -> AsyncIterator[PostgresIndexWriter]:
    """An engine belongs to one event loop, and each task runs its own."""
    engine = create_engine(settings, statement_timeout_ms=STATEMENT_TIMEOUT_MS)
    try:
        yield PostgresIndexWriter(session_factory(engine), delete_floor=settings.sync_delete_floor)
    finally:
        await engine.dispose()


@asynccontextmanager
async def _adapters(producer: ProducerKey) -> AsyncIterator[list[ProducerAdapter]]:
    adapters = build_adapters(settings.model_copy(update={"enabled_producers": (producer,)}))
    try:
        yield adapters
    finally:
        for adapter in adapters:
            await adapter.aclose()


async def _accounts(producer: ProducerKey) -> list[str]:
    async with _adapters(producer) as adapters:
        return [adapter.account for adapter in adapters]


async def _sync_source(producer: ProducerKey, account: str) -> None:
    async with _adapters(producer) as adapters:
        adapter = next((a for a in adapters if a.account == account), None)
        if adapter is None:
            log.warning("%s: a scheduled account is no longer configured", producer)
            return
        async with _index() as writer:
            await run_pass(adapter, writer, settings, owner=uuid4().hex)


@cache
def _embedder() -> Embedder:
    """Loaded once per worker process, when there is something to embed."""
    return load_embedder(settings)


async def _embed_pending() -> None:
    async with _index() as writer:
        await run_embed(writer, _embedder, settings)


async def _prune() -> None:
    async with _index() as writer:
        await writer.prune_runs(RUNS_KEPT_DAYS)


async def _resize_vector_index() -> Resize:
    # The build outlasts the request path's statement limit; the task's time limit bounds it.
    engine = create_engine(settings, statement_timeout_ms=VECTOR_INDEX_TIME_LIMIT_S * 1000)
    sizing = Sizing(
        min_rows=settings.vector_index_min_rows,
        rows_per_list=settings.vector_index_rows_per_list,
        build_threads=settings.vector_index_build_threads,
    )
    try:
        return await resize(engine, sizing)
    finally:
        await engine.dispose()


@cache
def _redis() -> Redis:
    return Redis.from_url(
        str(settings.redis_url),
        socket_connect_timeout=REDIS_TIMEOUT_S,
        socket_timeout=REDIS_TIMEOUT_S,
    )


def _embed_lock() -> Lock:
    lock: Lock = _redis().lock(EMBED_LOCK, timeout=TIME_LIMIT_S, blocking=False)
    return lock


# --- tasks ---------------------------------------------------------------------------------------


@app.task(name=SCHEDULE_TASK)
def schedule_sync() -> None:
    """Queue one pass per account of every enabled producer."""
    _redis().set(BEAT_HEARTBEAT, int(time.time()))
    for producer in settings.enabled_producers:
        try:
            accounts = asyncio.run(_accounts(producer))
        except ValueError as error:  # a missing secret or a bad setting of this producer only
            log.error("%s is not scheduled: %s", producer, error)
            continue
        for account in accounts:
            sync_source.apply_async(args=(producer, account), expires=settings.sync_interval_s)


@app.task(
    name=SOURCE_TASK,
    bind=True,
    autoretry_for=(ProducerUnavailable,),
    retry_backoff=BACKOFF_BASE_S,
    retry_backoff_max=settings.sync_backoff_max_s,
    retry_jitter=False,
    max_retries=MAX_RETRIES,
    throws=(ProducerAuthFailed, ProducerShapeError),
)
def sync_source(self: Task[Any, Any], producer: ProducerKey, account: str) -> None:
    """One pass over one account."""
    try:
        asyncio.run(_sync_source(producer, account))
    except ProducerRateLimited as error:
        countdown = min(error.retry_after, settings.sync_backoff_max_s)
        raise self.retry(exc=error, countdown=countdown) from error


@app.task(name=EMBED_TASK)
def embed_pending() -> None:
    """Embed what is pending, unless another worker process is at it."""
    lock = _embed_lock()
    if not lock.acquire():
        return
    try:
        asyncio.run(_embed_pending())
    finally:
        lock.release()


@app.task(name=PRUNE_TASK)
def prune_runs() -> None:
    """Forget old run records."""
    asyncio.run(_prune())


@app.task(
    name=VECTOR_INDEX_TASK,
    time_limit=VECTOR_INDEX_TIME_LIMIT_S,
    soft_time_limit=VECTOR_INDEX_SOFT_TIME_LIMIT_S,
)
def size_vector_index() -> None:
    """Build the vector index again when its table has outgrown it; not while embedding."""
    if _embed_lock().locked():
        log.info("vector index: embedding is running, checked again next hour")
        return
    done = asyncio.run(_resize_vector_index())
    log.info(
        "vector index: %s (%d vectors, %d lists, %d wanted)",
        done.outcome,
        done.rows,
        done.lists,
        done.wanted,
    )
