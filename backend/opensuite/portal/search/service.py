"""Search and the library: candidates from the index and the producers, answered as moments."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from collections.abc import Callable, Sequence
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from prometheus_client import Histogram
from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError

from ...links import app_url
from ...registry import AppEntry
from ..embed import Embedder, load_embedder
from ..errors import PortalError
from ..index import AssetRow, IndexReader, Snippet, SourceRow
from ..index.reader import CHIPS
from ..producers.base import ProducerAdapter, ProducerError, ProducerNotFound
from ..producers.models import AppPath, AssetLink, LiveHit, ProducerKey, Thumbnail
from ..schemas import (
    AssetOut,
    ContextItemOut,
    ContextOut,
    MediaOut,
    MomentOut,
    SearchFilters,
    SearchOut,
    SearchParams,
    SourceState,
    SourceStatusOut,
    StatusOut,
)
from ..settings import MissingSecretError, PortalSettings
from .cursor import Position, decode, encode, query_hash
from .fusion import Hit, fuse
from .moments import Moment, build, facets, sort_key

log = logging.getLogger(__name__)

SEARCH_SECONDS = Histogram("opensuite_search_seconds", "Time to find and describe a page.")
QUERY_VECTOR_TTL_S = 3600
MODEL_RETRY_S = 60.0
LIVE_LIMIT = 50
CONTEXT_ITEMS = 100


class QueryVectors:
    """The vector of a search, kept in Redis by the search's hash; the model loads on first use."""

    def __init__(
        self,
        redis: Redis,
        settings: PortalSettings,
        load: Callable[[PortalSettings], Embedder] = load_embedder,
    ) -> None:
        self._redis = redis
        self._settings = settings
        self._load = load
        self._lock = asyncio.Lock()
        self._embedder: Embedder | None = None
        self._retry_at = 0.0
        self._made_by: str | None = None

    @property
    def model(self) -> str | None:
        """The ``embed_model.name`` ("name@revision") of the vectors this gives out.

        None until one has been given. A process has one configured model.
        """
        return self._made_by

    async def _model(self) -> Embedder | None:
        async with self._lock:
            if self._embedder is None and time.monotonic() >= self._retry_at:
                try:
                    self._embedder = await asyncio.to_thread(self._load, self._settings)
                except (ImportError, OSError, RuntimeError, ValueError) as error:
                    self._retry_at = time.monotonic() + MODEL_RETRY_S
                    log.warning("search is by words only: no model (%s)", type(error).__name__)
            return self._embedder

    async def vector(self, q: str) -> list[float] | None:
        """The vector of ``q``, or None while there is no model."""
        model = f"{self._settings.embed_model}\0{self._settings.embed_revision}\0{q}"
        key = f"opensuite:qvec:{hashlib.sha256(model.encode()).hexdigest()}"
        kept = None
        with suppress(RedisConnectionError, RedisTimeoutError):
            kept = await self._redis.get(key)
        if kept is not None:
            cached: tuple[str, list[float]] = json.loads(kept)
            self._made_by = cached[0]
            return cached[1]
        embedder = await self._model()
        if embedder is None:
            return None
        try:
            vector = await embedder.embed_query(q)
        except (OSError, RuntimeError, ValueError) as error:
            log.warning("search is by words only: embedding failed (%s)", type(error).__name__)
            return None
        self._made_by = f"{embedder.model_name}@{embedder.revision}"
        with suppress(RedisConnectionError, RedisTimeoutError):
            kept_as = json.dumps([self._made_by, vector])
            await self._redis.set(key, kept_as, ex=QUERY_VECTOR_TTL_S)
        return vector


@dataclass(frozen=True)
class Apps:
    """The producers' adapters and the app list, which together make the links."""

    adapters: Sequence[ProducerAdapter]
    entries: Sequence[AppEntry]

    def adapter(self, asset: AssetRow) -> ProducerAdapter | None:
        """The adapter of the account that has the asset.

        Never another account's: each reads with its own key and sees its own library.
        """
        return next(
            (a for a in self.adapters if (a.key, a.account) == (asset.producer, asset.account)),
            None,
        )

    def url(self, path: AppPath, host: str) -> str | None:
        """The path on the visitor's host, or None when the app is not in the list."""
        entry = next((e for e in self.entries if e.id == path.app_id), None)
        if entry is None:
            return None
        return app_url(entry.host or host, entry.scheme, entry.port, path.path)

    def open_url(self, asset: AssetRow, t: float | None, host: str) -> str | None:
        """Where the asset opens in its app."""
        adapter = self.adapter(asset)
        if adapter is None:
            return None
        return self.url(adapter.open_link(asset_link(asset), t), host)


def asset_link(asset: AssetRow) -> AssetLink:
    """What an adapter needs of a stored asset."""
    return AssetLink(external_id=asset.external_id, kind=asset.kind, link=dict(asset.link))


def asset_out(asset: AssetRow) -> AssetOut:
    """The wire form of a stored asset."""
    return AssetOut(
        id=asset.public_id,
        app=asset.producer,
        kind=asset.kind,
        title=asset.title,
        duration_s=asset.duration_s,
        captured_at=asset.captured_at,
    )


def _wants_live(producer: ProducerKey, filters: SearchFilters) -> bool:
    """Live hits have no item: a speaker or an item-only chip rules them out."""
    if filters.speaker or (filters.app and filters.app != producer):
        return False
    if not filters.kind:
        return True
    wanted = {kind for chip in filters.kind for kind in (CHIPS[chip][1] or ())}
    has = ("audio", "recording") if producer == "openaudio" else ("photo", "video")
    return bool(wanted.intersection(has))


def _state(source: SourceRow) -> SourceState:
    if source.last_error_code == "auth_failed":
        return "auth_failed"
    if source.last_error_code == "delete_guard":
        return "delete_guard"
    if source.failures:
        return "backing_off"
    return "ok" if source.last_success_at else "never"


class Search:
    """:class:`SearchService`, built for one request on its reader."""

    def __init__(
        self, reader: IndexReader, apps: Apps, vectors: QueryVectors, settings: PortalSettings
    ) -> None:
        self._reader = reader
        self.apps = apps
        self._vectors = vectors
        self._settings = settings

    async def _ask_producers(
        self, q: str, filters: SearchFilters
    ) -> tuple[list[tuple[ProducerKey, list[LiveHit]]], list[ProducerKey]]:
        """Every live search at once under one deadline; a late or failed one is named."""
        answers: list[tuple[ProducerKey, list[LiveHit]]] = []
        failed: set[ProducerKey] = set()
        limit = min(LIVE_LIMIT, self._settings.search_candidates)

        async def ask(adapter: ProducerAdapter) -> None:
            try:
                async with asyncio.timeout(self._settings.live_deadline_ms / 1000):
                    hits = await adapter.live_search(q, limit)
            except (ProducerError, TimeoutError, ValueError) as error:
                log.warning("live search of %s: %s", adapter.key, type(error).__name__)
                failed.add(adapter.key)
                return
            if hits:
                answers.append((adapter.key, hits))

        asked = [a for a in self.apps.adapters if _wants_live(a.key, filters)]
        async with asyncio.TaskGroup() as group:
            for adapter in asked:
                group.create_task(ask(adapter))
        # Answers arrive in any order; the fused scores must not depend on it.
        order = [a.key for a in asked]
        answers.sort(key=lambda pair: order.index(pair[0]))
        return answers, sorted(failed)

    async def _stored_live_hits(
        self, answers: list[tuple[ProducerKey, list[LiveHit]]], filters: SearchFilters
    ) -> list[list[Hit]]:
        wanted: dict[ProducerKey, list[str]] = {}
        for producer, hits in answers:
            wanted.setdefault(producer, []).extend(hit.external_id for hit in hits)
        stored = {
            producer: await self._reader.by_external_ids(producer, ids, filters)
            for producer, ids in wanted.items()
        }
        return [
            [
                Hit.live(stored[producer][hit.external_id], hit)
                for hit in hits
                if hit.external_id in stored[producer]
            ]
            for producer, hits in answers
        ]

    async def find(self, q: str, filters: SearchFilters) -> tuple[list[Moment], list[ProducerKey]]:
        """Every moment of the fused candidates, in order, and the producers that did not answer."""
        limit = self._settings.search_candidates
        live = asyncio.create_task(self._ask_producers(q, filters))
        try:
            # One session: the index is read in turn while the producers answer.
            lexical = await self._reader.lexical(q, filters, limit)
            vector = await self._vectors.vector(q)
            nearest = await self._reader.nearest(vector, filters, limit) if vector else []
            answers, partial = await live
        finally:
            if not live.done():
                live.cancel()
                with suppress(asyncio.CancelledError):
                    await live
        fused = fuse(
            [Hit.indexed(c) for c in lexical],
            [Hit.indexed(c) for c in nearest],
            *await self._stored_live_hits(answers, filters),
            k=self._settings.rrf_k,
        )
        return build(fused, gap_s=self._settings.merge_gap_s), partial

    async def newest(
        self, words: str, filters: SearchFilters, limit: int, external_prefix: str = ""
    ) -> list[Moment]:
        """A moment of each of the newest assets that hold one of ``words``, newest first."""
        rows = await self._reader.newest(words, filters, limit, external_prefix)
        found = [Hit.indexed(c) for c in rows]
        # Fusing the one list scores by rank, so the moments keep the order of time.
        return build(fuse(found, k=self._settings.rrf_k), gap_s=self._settings.merge_gap_s)

    async def describe(self, q: str, moments: Sequence[Moment], host: str) -> list[MomentOut]:
        """The wire form of the moments that are shown, with their snippets."""
        ids = [m.snippet_item for m in moments if m.snippet_item is not None]
        snippets = await self._reader.snippets(q, ids)
        out = []
        for moment in moments:
            asset = moment.asset
            snippet = snippets.get(moment.snippet_item or 0)
            if snippet is None or not snippet.text:
                snippet = Snippet(asset.title)
            start = moment.start_s if moment.timed else None
            out.append(
                MomentOut(
                    key=moment.key,
                    asset=asset_out(asset),
                    start_s=moment.start_s,
                    end_s=moment.end_s,
                    snippet=snippet.text,
                    marks=list(snippet.marks),
                    reasons=moment.reasons,
                    speaker=moment.speaker,
                    person=moment.person,
                    has_thumbnail=asset.kind in ("photo", "video")
                    and asset.producer != "openaudio",
                    open=self.apps.open_url(asset, start, host),
                )
            )
        return out

    async def _index_age(self) -> float | None:
        """Seconds since the account that is furthest behind last finished a pass."""
        finished = [s.last_success_at for s in await self._reader.sources() if s.last_success_at]
        if not finished:
            return None
        return max(0.0, (datetime.now(UTC) - min(finished)).total_seconds())

    async def search(self, params: SearchParams, *, host: str) -> SearchOut:
        """One page."""
        with SEARCH_SECONDS.time():
            q = params.q.replace("\0", "")
            digest = query_hash(q, params)
            after = None
            if params.cursor:
                after = decode(self._secret(), digest, params.cursor)
            moments, partial = await self.find(q, params)
            rest = moments
            if after:
                last = sort_key(after.score, after.captured, after.key)
                rest = [m for m in moments if m.order > last]
            limit = params.limit or self._settings.page_size
            page = rest[:limit]
            next_cursor = None
            if len(rest) > limit:
                end = page[-1]
                position = Position(end.score, end.captured, end.key)
                next_cursor = encode(self._secret(), digest, position)
            return SearchOut(
                moments=await self.describe(q, page, host),
                facets=facets(moments),
                partial=partial,
                next_cursor=next_cursor,
                index_age_s=await self._index_age(),
            )

    def _secret(self) -> str:
        try:
            return self._settings.secret("cursor_secret")
        except MissingSecretError as error:
            log.error("%s", error)
            raise PortalError(503, "not_ready", "Paging is not set up yet.") from None


class Library:
    """:class:`LibraryService`, built for one request on its reader."""

    def __init__(self, reader: IndexReader, apps: Apps) -> None:
        self._reader = reader
        self._apps = apps

    async def _asset(self, public_id: UUID) -> AssetRow:
        asset = await self._reader.asset(public_id)
        if asset is None:
            raise PortalError(404, "not_found", "That is not in the archive.")
        return asset

    async def _media(self, asset: AssetRow, t: float, host: str) -> MediaOut | None:
        adapter = self._apps.adapter(asset)
        if adapter is None:
            return None
        try:
            media = await adapter.media(asset_link(asset), t)
        except ProducerError as error:
            # The lines and the Open link still help without a player.
            log.warning("media of %s: %s", asset.producer, type(error).__name__)
            return None
        if media is None:
            return None
        return MediaOut(kind=media.kind, url=self._apps.url(media.url, host))

    async def context(self, asset: UUID, *, t: float, span_s: float, host: str) -> ContextOut:
        """The asset around ``t``."""
        row = await self._asset(asset)
        items = await self._reader.items_around(row.id, t=t, span_s=span_s, limit=CONTEXT_ITEMS)
        return ContextOut(
            asset=asset_out(row),
            items=[
                ContextItemOut(
                    id=item.public_id,
                    kind=item.kind,
                    start_s=item.start_s,
                    end_s=item.end_s,
                    text=item.text,
                    label=item.label,
                    speaker=item.speaker,
                )
                for item in items
            ],
            media=await self._media(row, t, host),
            open=self._apps.open_url(row, t, host),
        )

    async def thumbnail(self, asset: UUID) -> Thumbnail:
        """The asset's picture."""
        row = await self._asset(asset)
        missing = PortalError(404, "not_found", "There is no picture of that.")
        adapter = self._apps.adapter(row)
        if adapter is None:
            raise missing
        try:
            return await adapter.thumbnail(row.external_id)
        except ProducerNotFound:
            raise missing from None
        except ProducerError as error:
            log.warning("thumbnail of %s: %s", row.producer, type(error).__name__)
            raise PortalError(
                503,
                "index_unavailable",
                "The app with that picture did not answer.",
                retry_after=30,
            ) from None

    async def status(self) -> StatusOut:
        """Every source's state."""
        return StatusOut(
            sources=[
                SourceStatusOut(
                    app=source.producer,
                    name=source.name,
                    account=source.account,
                    state=_state(source),
                    last_success_at=source.last_success_at,
                    last_attempt_at=source.last_attempt_at,
                    next_attempt_at=source.next_attempt_at,
                    asset_count=source.asset_count,
                    item_count=source.item_count,
                )
                for source in await self._reader.sources()
            ]
        )
