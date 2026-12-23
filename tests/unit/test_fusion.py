"""Reciprocal rank fusion, and the producers' live hits joining it.

The builders and in-memory stand-ins here are shared by the other portal tests.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any, cast
from uuid import UUID

import pytest
from redis.asyncio import Redis
from sqlalchemy import make_url
from sqlalchemy.ext.asyncio import AsyncSession

from opensuite.portal.embed import Embedder
from opensuite.portal.errors import PortalError
from opensuite.portal.index import AssetRow, Candidate, ItemRow, Snippet, SourceRow, Window
from opensuite.portal.index.reader import SqlIndexReader
from opensuite.portal.producers.base import ProducerAdapter, ProducerUnavailable
from opensuite.portal.producers.models import (
    AppPath,
    AssetKind,
    AssetLink,
    LiveHit,
    MediaLink,
    ProducerKey,
    Thumbnail,
)
from opensuite.portal.schemas import ItemKind, SearchFilters, SearchParams
from opensuite.portal.search.fusion import Hit, fuse
from opensuite.portal.search.service import Apps, Library, QueryVectors, Search
from opensuite.portal.settings import PortalSettings
from opensuite.registry import AppEntry

CURSOR_SECRET = "cursor-secret-for-tests"


def asset(
    number: int = 1,
    *,
    producer: ProducerKey = "opentranscribe",
    kind: AssetKind = "recording",
    title: str | None = None,
    captured_at: datetime | None = datetime(2026, 3, 1, 12, 0, tzinfo=UTC),
) -> AssetRow:
    return AssetRow(
        id=number,
        public_id=UUID(int=number),
        producer=producer,
        account="reader",
        external_id=f"ext-{number}",
        kind=kind,
        title=title or f"Recording {number}",
        duration_s=600.0,
        captured_at=captured_at,
        link={},
    )


def candidate(
    item: int,
    owner: AssetRow,
    start: float | None = 0.0,
    *,
    kind: ItemKind = "transcript",
    speaker: str | None = None,
) -> Candidate:
    end = None if start is None else start + 2
    return Candidate(item, owner, kind, start, end, speaker, None)


def hit(item: int, owner: AssetRow, start: float | None = 0.0) -> Hit:
    end = None if start is None else start + 2
    return Hit(asset=owner, kind="transcript", start_s=start, end_s=end, item_id=item)


class MemoryRedis:
    """The few Redis commands the portal uses, without expiry."""

    def __init__(self) -> None:
        self.values: dict[str, bytes] = {}
        self.expiry: dict[str, int] = {}

    async def set(self, key: str, value: bytes | str, ex: int | None = None) -> None:
        self.values[key] = value.encode() if isinstance(value, str) else value
        self.expiry[key] = ex or 0

    async def get(self, key: str) -> bytes | None:
        return self.values.get(key)

    async def exists(self, key: str) -> int:
        return int(key in self.values)

    async def delete(self, key: str) -> None:
        self.values.pop(key, None)


class MemoryReader:
    """An index with fixed answers that records what it was asked."""

    def __init__(
        self,
        *,
        lexical: Sequence[Candidate] = (),
        nearest: Sequence[Candidate] = (),
        assets: Sequence[AssetRow] = (),
        items: Sequence[ItemRow] = (),
        sources: Sequence[SourceRow] = (),
    ) -> None:
        self.recent: list[Candidate] = []
        self.recent_of: tuple[str | None, int, str] | None = None
        self.recent_asked: list[tuple[str, list[str]]] = []
        self.found = list(lexical)
        self.close = list(nearest)
        self.assets = list(assets)
        self.items = list(items)
        self.rows = list(sources)
        self.windows: list[Window] = []
        self.queries: list[str] = []

    async def lexical(self, q: str, filters: SearchFilters, limit: int) -> list[Candidate]:
        self.queries.append(q)
        return self.found[:limit]

    async def nearest(
        self, vector: Sequence[float], filters: SearchFilters, limit: int
    ) -> list[Candidate]:
        return self.close[:limit]

    async def newest(
        self, words: str, filters: SearchFilters, limit: int, external_prefix: str = ""
    ) -> list[Candidate]:
        self.recent_asked.append((words, list(filters.kind)))
        self.recent_of = (filters.app, limit, external_prefix)
        return self.recent[:limit]

    async def by_external_ids(
        self, producer: ProducerKey, external_ids: Sequence[str], filters: SearchFilters
    ) -> dict[str, AssetRow]:
        return {
            row.external_id: row
            for row in self.assets
            if row.producer == producer and row.external_id in external_ids
        }

    async def snippets(self, q: str, item_ids: Sequence[int]) -> dict[int, Snippet]:
        return {item: Snippet(f"words of {item}", ((0, 5),)) for item in item_ids}

    async def context(self, windows: Sequence[Window]) -> list[list[ItemRow]]:
        self.windows.extend(windows)
        return [list(self.items) for _ in windows]

    async def asset(self, public_id: UUID) -> AssetRow | None:
        return next((row for row in self.assets if row.public_id == public_id), None)

    async def items_around(
        self, asset_id: int, *, t: float, span_s: float, limit: int
    ) -> list[ItemRow]:
        return self.items[:limit]

    async def sources(self) -> list[SourceRow]:
        return self.rows


class FakeAdapter:
    """One producer account: a live search that answers, is slow or is down."""

    def __init__(
        self,
        key: ProducerKey,
        hits: list[LiveHit] | None = None,
        *,
        error: Exception | None = None,
        delay_s: float = 0,
        account: str = "reader",
    ) -> None:
        self.key: ProducerKey = key
        self.account = account
        self.pictured: list[str] = []
        self.hits = hits
        self.error = error
        self.delay_s = delay_s
        self.asked: list[str] = []

    async def live_search(self, q: str, limit: int) -> list[LiveHit] | None:
        self.asked.append(q)
        await asyncio.sleep(self.delay_s)
        if self.error:
            raise self.error
        return self.hits

    def open_link(self, asset: AssetLink, t: float | None) -> AppPath:
        at = "" if t is None else f"?t={t:g}"
        return AppPath(app_id=self.key, path=f"/{self.account}/{asset.external_id}{at}")

    async def media(self, asset: AssetLink, t: float | None) -> MediaLink | None:
        return None  # as OpenProcessor: a picture, no player

    async def thumbnail(self, external_id: str) -> Thumbnail:
        self.pictured.append(external_id)
        return Thumbnail(content=b"picture", content_type="image/jpeg")


def app_entry(key: ProducerKey = "opentranscribe", port: int = 5173) -> AppEntry:
    return AppEntry.model_validate(
        {
            "id": key,
            "name": key,
            "group": "media",
            "description": "An app.",
            "icon": "chat",
            "port": port,
        }
    )


def settings(**values: object) -> PortalSettings:
    return PortalSettings.model_validate({"cursor_secret": CURSOR_SECRET} | values)


def no_model(_: PortalSettings) -> Embedder:
    raise OSError("no weights here")


def search_service(reader: MemoryReader, *adapters: FakeAdapter, **values: object) -> Search:
    config = settings(**values)
    vectors = QueryVectors(cast(Redis, MemoryRedis()), config, load=no_model)
    entries = (app_entry(), app_entry("openaudio", 5473))
    # The fake has the part of the adapter that search uses.
    apps = Apps(cast("Sequence[ProducerAdapter]", adapters), entries)
    return Search(reader, apps, vectors, config)


def test_an_item_found_twice_outranks_one_found_once() -> None:
    owner = asset()
    both, lexical_only = hit(1, owner, 0), hit(2, owner, 100)

    scores = {f.hit.item_id: f.score for f in fuse([lexical_only, both], [both], k=60)}

    assert scores == {1: 1 / 62 + 1 / 61, 2: 1 / 61}


def test_only_the_first_list_marks_a_hit_as_having_the_words() -> None:
    owner = asset()

    fused = fuse([hit(1, owner)], [hit(2, owner, 50)], k=60)

    assert {f.hit.item_id: f.lexical for f in fused} == {1: True, 2: False}


def test_live_hits_of_one_place_are_one_hit() -> None:
    owner = asset(producer="openaudio", kind="audio")
    live = Hit(asset=owner, kind=None, start_s=4.0, end_s=9.0)

    fused = fuse([], [live], [live], k=60)

    assert [(f.hit, f.score) for f in fused] == [(live, 2 / 61)]


async def test_a_live_hit_finds_what_has_no_text() -> None:
    sound = asset(7, producer="openaudio", kind="audio", title="Garden")
    reader = MemoryReader(assets=[sound])
    live = FakeAdapter("openaudio", [LiveHit(external_id="ext-7", start_s=3, end_s=8)])

    page = await search_service(reader, live).search(SearchParams(q="birds"), host="nas.test")

    assert [(m.reasons, m.start_s, m.snippet) for m in page.moments] == [(["sound"], 3.0, "Garden")]
    assert page.moments[0].open == "http://nas.test:5473/reader/ext-7?t=3"
    assert page.partial == []


async def test_a_snippet_with_no_words_falls_back_to_the_title() -> None:
    class Wordless(MemoryReader):
        async def snippets(self, q: str, item_ids: Sequence[int]) -> dict[int, Snippet]:
            return {item: Snippet("") for item in item_ids}

    reader = Wordless(lexical=[candidate(1, asset(title="Garden"), kind="event")])

    page = await search_service(reader).search(SearchParams(q="bark"), host="nas.test")

    assert [m.snippet for m in page.moments] == ["Garden"]


async def test_a_slow_or_failing_producer_is_named_and_the_rest_answers() -> None:
    owner = asset()
    reader = MemoryReader(lexical=[candidate(1, owner)])
    slow = FakeAdapter("openaudio", [], delay_s=5)
    down = FakeAdapter("openprocessor", error=ProducerUnavailable())

    async with asyncio.timeout(2):
        page = await search_service(reader, slow, down, live_deadline_ms=20).search(
            SearchParams(q="dog"), host="nas.test"
        )

    assert sorted(page.partial) == ["openaudio", "openprocessor"]
    assert [m.asset.id for m in page.moments] == [owner.public_id]


async def test_live_search_is_not_asked_when_the_filters_rule_it_out() -> None:
    audio = FakeAdapter("openaudio", [])
    photos = FakeAdapter("openprocessor", [])
    service = search_service(MemoryReader(), audio, photos)

    for params in (
        SearchParams(q="a", speaker="Ann"),
        SearchParams(q="b", kind=["said", "face", "text"]),
        SearchParams(q="c", app="opentranscribe"),
        SearchParams(q="d", kind=["sound"]),
        SearchParams(q="e", kind=["photo"]),
    ):
        await service.search(params, host="nas.test")

    assert (audio.asked, photos.asked) == (["d"], ["e"])


def library_of(owner: AssetRow, *adapters: FakeAdapter) -> Library:
    apps = Apps(cast("Sequence[ProducerAdapter]", adapters), (app_entry("openprocessor", 5284),))
    return Library(MemoryReader(assets=[owner]), apps)


async def test_preview_and_link_come_from_the_account_that_has_the_asset() -> None:
    photo = replace(asset(producer="openprocessor", kind="photo"), account="second")
    first = FakeAdapter("openprocessor", account="first")
    second = FakeAdapter("openprocessor", account="second")
    library = library_of(photo, first, second)

    context = await library.context(photo.public_id, t=0, span_s=60, host="nas.test")
    picture = await library.thumbnail(photo.public_id)

    assert context.open == "http://nas.test:5284/second/ext-1?t=0"
    assert context.media is None
    assert picture.content == b"picture"
    assert (first.pictured, second.pictured) == ([], ["ext-1"])


async def test_an_asset_of_an_account_that_is_gone_has_no_link_and_no_picture() -> None:
    photo = replace(asset(producer="openprocessor", kind="photo"), account="removed")
    library = library_of(photo, FakeAdapter("openprocessor", account="first"))

    context = await library.context(photo.public_id, t=0, span_s=60, host="nas.test")
    with pytest.raises(PortalError) as refused:
        await library.thumbnail(photo.public_id)

    assert context.open is None
    assert refused.value.code == "not_found"


class Model:
    model_name, revision, dim = "bge", "abc123", 384

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [await self.embed_query(t) for t in texts]

    async def embed_query(self, text: str) -> list[float]:
        return [0.5] * self.dim


class RecordingSession:
    """A database session that keeps the statements and finds nothing."""

    def __init__(self) -> None:
        self.statements: list[Any] = []

    @asynccontextmanager
    async def begin(self) -> AsyncIterator[None]:
        yield

    async def execute(self, statement: Any) -> Any:
        self.statements.append(statement)
        return SimpleNamespace(all=list)

    def vector_queries(self) -> list[tuple[str, dict[str, Any]]]:
        dialect = make_url("postgresql+psycopg://").get_dialect()()
        compiled = [s.compile(dialect=dialect) for s in self.statements]
        return [(str(c), dict(c.params)) for c in compiled if "item_embedding" in str(c)]


async def search_the_database(vectors: QueryVectors, q: str) -> RecordingSession:
    session = RecordingSession()
    reader = SqlIndexReader(cast(AsyncSession, session), lambda: vectors.model)
    await Search(reader, Apps((), ()), vectors, settings()).search(SearchParams(q=q), host="nas")
    return session


async def test_only_vectors_of_the_model_that_made_the_query_are_compared() -> None:
    redis, config = cast(Redis, MemoryRedis()), settings()
    loaded = QueryVectors(redis, config, load=lambda _: Model())
    first = await search_the_database(loaded, "dog")
    # Another process's worth of state: the vector now comes from the cache, no model is loaded.
    cached = await search_the_database(QueryVectors(redis, config, load=no_model), "dog")

    for session in (first, cached):
        [(sql, params)] = session.vector_queries()
        assert "item_embedding.model_id = (SELECT embed_model.id" in sql
        assert "bge@abc123" in params.values()


async def test_without_a_model_no_vectors_are_compared() -> None:
    vectors = QueryVectors(cast(Redis, MemoryRedis()), settings(), load=no_model)

    session = await search_the_database(vectors, "dog")

    assert session.vector_queries() == []
    assert session.statements


async def test_links_into_an_app_behind_a_gate_use_its_open_url() -> None:
    photo = asset(producer="openprocessor", kind="photo")
    adapter = FakeAdapter("openprocessor", account="reader")
    entry = app_entry("openprocessor", 5284).model_copy(
        update={"open_url": "https://photos.home.example.org/"}
    )
    apps = Apps(cast("Sequence[ProducerAdapter]", (adapter,)), (entry,))

    context = await Library(MemoryReader(assets=[photo]), apps).context(
        photo.public_id, t=0, span_s=60, host="nas.test"
    )

    assert context.open == "https://photos.home.example.org/reader/ext-1?t=0"
