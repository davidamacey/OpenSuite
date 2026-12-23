"""The read side of the index: every query of search, preview, status and questions.

Each query is built by a ``*_statement`` function, so that the plan tests explain exactly what
runs. Every method is one short transaction: no connection is held while a producer or the
language model is being called.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID

from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError
from sqlalchemy import (
    BigInteger,
    ColumnElement,
    Double,
    Float,
    Row,
    Select,
    Text,
    and_,
    bindparam,
    cast,
    column,
    exists,
    false,
    func,
    literal,
    or_,
    select,
    true,
)
from sqlalchemy.dialects.postgresql import ARRAY, TSQUERY
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Asset, EmbedModel, Item, ItemEmbedding, Person, Producer, Source
from ..producers.models import AssetKind, ProducerKey
from ..schemas import ItemKind, SearchFilters, SearchKind
from . import AssetRow, Candidate, ItemRow, Snippet, SourceRow, Window

# What a request answers 503 to: the pool, the database or Redis did not answer.
STORE_ERRORS = (PoolTimeoutError, OperationalError, RedisConnectionError, RedisTimeoutError)

# Control characters around a match in a headline; they are turned into ranges, never sent.
MARK_START, MARK_STOP = "\x02", "\x03"
_HEADLINE = f'StartSel="{MARK_START}", StopSel="{MARK_STOP}", MaxWords=35, MinWords=15'
WHOLE_BODY_CHARS = 300  # a text this short is its own snippet
CONTEXT_PER_WINDOW = 80
# Matches of a word that are ranked: its newest. See lexical_statement.
RANK_WINDOW = 10_000

# A select of any number of columns.
Query = Select[*tuple[Any, ...]]

# What each facet chip means. A chip names item kinds, asset kinds or both; None is "any".
CHIPS: dict[SearchKind, tuple[tuple[ItemKind, ...] | None, tuple[AssetKind, ...] | None]] = {
    "said": (("transcript", "summary"), None),
    "sound": (("event", "emotion", "label", "caption"), ("audio", "recording")),
    "photo": (None, ("photo",)),
    "video": (None, ("video",)),
    "face": (("face",), None),
    "text": (("ocr",), None),
    "doc": (None, ("document",)),
}

_ASSET_COLUMNS = (
    Asset.id.label("asset_id"),
    Asset.public_id.label("asset_public_id"),
    Producer.key.label("producer"),
    Source.account,
    Asset.external_id,
    Asset.kind.label("asset_kind"),
    Asset.title,
    Asset.duration_s,
    Asset.captured_at,
    Asset.link,
)
_ITEM_COLUMNS = (
    Item.public_id,
    Item.kind,
    Item.start_s,
    Item.end_s,
    Item.text,
    Item.label,
    Item.speaker,
)


def _day(value: date) -> datetime:
    return datetime.combine(value, time.min, tzinfo=UTC)


def _asset_filters(filters: SearchFilters) -> list[ColumnElement[bool]]:
    clauses: list[ColumnElement[bool]] = []
    if filters.app:
        clauses.append(Producer.key == filters.app)
    if filters.date_from:
        clauses.append(Asset.captured_at >= _day(filters.date_from))
    if filters.date_to and filters.date_to < date.max:
        clauses.append(Asset.captured_at < _day(filters.date_to + timedelta(days=1)))
    return clauses


def _chip(kind: SearchKind) -> ColumnElement[bool]:
    items, assets = CHIPS[kind]
    clauses: list[ColumnElement[bool]] = []
    if items:
        clauses.append(Item.kind.in_(items))
    if assets:
        clauses.append(Asset.kind.in_(assets))
    return and_(*clauses)


def _item_filters(filters: SearchFilters) -> list[ColumnElement[bool]]:
    clauses = _asset_filters(filters)
    if filters.kind:
        clauses.append(or_(*(_chip(kind) for kind in filters.kind)))
    if filters.speaker:
        clauses.append(Item.speaker == filters.speaker)
    return clauses


def _with_source(statement: Query) -> Query:
    return statement.join(Source, Source.id == Asset.source_id).join(
        Producer, Producer.id == Source.producer_id
    )


def _described(statement: Query) -> Query:
    joined = _with_source(statement.join(Asset, Asset.id == Item.asset_id))
    return joined.outerjoin(Person, Person.id == Item.person_id)


def _candidates(statement: Query, filters: SearchFilters) -> Query:
    return _described(statement).where(*_item_filters(filters))


def _reads_asset(filters: SearchFilters) -> bool:
    return bool(_asset_filters(filters)) or any(CHIPS[kind][1] for kind in filters.kind)


def _candidate_columns() -> Query:
    return select(
        Item.id.label("item_id"),
        Item.kind.label("item_kind"),
        Item.start_s,
        Item.end_s,
        Item.speaker,
        Person.name.label("person"),
        *_ASSET_COLUMNS,
    )


def _words(q: str) -> ColumnElement[Any]:
    return func.websearch_to_tsquery("english", q)


def lexical_statement(
    q: str, filters: SearchFilters, limit: int, *, window: int = RANK_WINDOW
) -> Query:
    """Q-lex: ``ix_item_search`` for most words, ``pk_item`` backwards for a very common one.

    Each match is ranked by reading its ``search`` vector, which PostgreSQL's documentation
    calls unavoidable and slow for a large set of matches (12.3.3, Ranking Search Results). A
    word in half of 1 M items took 1.5 s. So only the newest ``window`` matches are ranked: in
    the range PostgreSQL suggests for ``gin_fuzzy_search_limit`` (12.9, GIN Tips), but the same
    subset every time, so a page and the next agree. A word with fewer matches ranks them all.
    Measured at 1 M with 10 000: at most about 180 ms for any word (5 000 and 20 000 had worse
    cases, as the planner picks between this index and ``ix_item_search``). They are ranked on
    the item alone, joined to their assets only where a filter needs it, and only the best
    ``limit`` are described.
    """
    matches = select(Item.id, Item.search).select_from(Item)
    if _reads_asset(filters):
        matches = _with_source(matches.join(Asset, Asset.id == Item.asset_id))
    newest = (
        matches.where(Item.search.bool_op("@@")(_words(q)), *_item_filters(filters))
        .order_by(Item.id.desc())
        .limit(window)
        .subquery("newest")
    )
    rank = func.ts_rank_cd(newest.c.search, _words(q), 32).label("rank")
    best = (
        select(newest.c.id, rank).order_by(rank.desc(), newest.c.id).limit(limit).subquery("best")
    )
    return _described(
        _candidate_columns().select_from(best).join(Item, Item.id == best.c.id)
    ).order_by(best.c.rank.desc(), best.c.id)


def _any_word(words: str) -> ColumnElement[Any]:
    """A query that any one of the words meets; no words (or only stop words) is an empty query."""
    all_words = cast(func.plainto_tsquery("english", words), Text)
    return cast(func.replace(all_words, " & ", " | "), TSQUERY)


def newest_statement(words: str, filters: SearchFilters, limit: int) -> Query:
    """Q-newest: the newest assets with an item that holds one of the words, one item of each.

    Without words, the newest assets. ``ix_asset_captured_at_id`` gives them in time order and
    ``ix_item_asset_id_start_s`` each one's items; for a rare word the planner may start from
    ``ix_item_search`` instead. Undated assets are never the newest.
    """
    wanted = _any_word(words)
    matches = [
        Item.asset_id == Asset.id,
        or_(func.numnode(wanted) == 0, Item.search.bool_op("@@")(wanted)),
    ]
    if filters.kind:
        matches.append(or_(*(_chip(kind) for kind in filters.kind)))
    if filters.speaker:
        matches.append(Item.speaker == filters.speaker)
    newest = (
        _with_source(select(Asset.id).select_from(Asset))
        .where(
            Asset.captured_at.is_not(None),
            exists(select(Item.id).where(*matches).correlate(Asset)),
            *_asset_filters(filters),
        )
        .order_by(Asset.captured_at.desc(), Asset.id.desc())
        .limit(limit)
        .subquery("newest")
    )
    # What the asset says about the moment, rather than its title, when it says anything.
    one = (
        select(Item.id, Item.kind, Item.start_s, Item.end_s, Item.speaker, Item.person_id)
        .where(*matches)
        .order_by(Item.kind == "title", Item.start_s, Item.id)
        .limit(1)
        .correlate(Asset)
        .lateral("one")
    )
    statement = select(
        one.c.id.label("item_id"),
        one.c.kind.label("item_kind"),
        one.c.start_s,
        one.c.end_s,
        one.c.speaker,
        Person.name.label("person"),
        *_ASSET_COLUMNS,
    ).select_from(newest)
    joined = _with_source(statement.join(Asset, Asset.id == newest.c.id)).join(one, true())
    return joined.outerjoin(Person, Person.id == one.c.person_id).order_by(
        Asset.captured_at.desc(), Asset.id.desc()
    )


def nearest_statement(
    vector: Sequence[float], model: str, filters: SearchFilters, limit: int
) -> Query:
    """Q-vec: ``ix_item_embedding_embedding``. Ordered by distance alone, so the index serves it.

    Vectors of another model cannot be compared with this one: only those of ``model`` (an
    ``embed_model.name``) are read. Items it has not embedded yet are still found by their words.
    """
    wanted = bindparam("vector", list(vector), type_=ItemEmbedding.embedding.type)
    distance = ItemEmbedding.embedding.op("<=>", return_type=Float)(wanted)
    joined = _candidate_columns().select_from(ItemEmbedding)
    current = select(EmbedModel.id).where(EmbedModel.name == model).scalar_subquery()
    return (
        _candidates(joined.join(Item, Item.id == ItemEmbedding.item_id), filters)
        .where(ItemEmbedding.model_id == current)
        .order_by(distance)
        .limit(limit)
    )


def external_ids_statement(
    producer: ProducerKey, external_ids: Sequence[str], filters: SearchFilters
) -> Query:
    """Live hits to assets: ``uq_asset_source_id_external_id``."""
    statement = _with_source(select(*_ASSET_COLUMNS).select_from(Asset)).where(
        Producer.key == producer,
        Asset.external_id == func.any(literal(list(external_ids), ARRAY(Asset.external_id.type))),
        *_asset_filters(filters),
    )
    if filters.kind:
        # A live hit has no item: only the chips that name an asset kind can match it.
        kinds = [assets for kind in filters.kind if (assets := CHIPS[kind][1])]
        statement = statement.where(or_(false(), *(Asset.kind.in_(assets) for assets in kinds)))
    return statement


def _item_ids(item_ids: Sequence[int]) -> ColumnElement[Any]:
    return literal(list(item_ids), ARRAY(BigInteger))


def snippets_statement(q: str, item_ids: Sequence[int]) -> Query:
    """Headlines of one page's items, each with the text it was cut from: ``pk_item``."""
    body = func.coalesce(func.nullif(Item.text, ""), Item.label, "")
    headline = func.ts_headline("english", body, _words(q), _HEADLINE)
    return select(Item.id, body.label("body"), headline.label("headline")).where(
        Item.id == func.any(_item_ids(item_ids))
    )


def context_statement(windows: Sequence[Window], per_window: int) -> Query:
    """Q-context: ``ix_item_asset_id_start_s``, once per window in one query."""
    wanted = (
        func.unnest(
            literal([w.asset_id for w in windows], ARRAY(BigInteger)),
            literal([w.start_s for w in windows], ARRAY(Double)),
            literal([w.end_s for w in windows], ARRAY(Double)),
        )
        .table_valued(
            column("asset_id", BigInteger),
            column("start_s", Double),
            column("end_s", Double),
            with_ordinality="position",
        )
        .render_derived(name="wanted")
    )
    near = (
        select(*_ITEM_COLUMNS)
        .where(
            Item.asset_id == wanted.c.asset_id,
            Item.kind != "title",
            or_(
                Item.start_s.is_(None),
                and_(Item.start_s <= wanted.c.end_s, Item.end_s >= wanted.c.start_s),
            ),
        )
        .order_by(Item.start_s, Item.id)
        .limit(per_window)
        .lateral("near")
    )
    return (
        select(wanted.c.position, *near.c)
        .select_from(wanted)
        .join(near, true())
        .order_by(wanted.c.position, near.c.start_s)
    )


def asset_statement(public_id: UUID) -> Query:
    """One asset: ``uq_asset_public_id``."""
    return _with_source(select(*_ASSET_COLUMNS).select_from(Asset)).where(
        Asset.public_id == public_id
    )


def items_around_statement(asset_id: int, *, t: float, span_s: float, limit: int) -> Query:
    """Lines around ``t``, and the untimed ones: ``ix_item_asset_id_start_s``."""
    first, last = float(t - span_s), float(t + span_s)
    return (
        select(*_ITEM_COLUMNS)
        .where(
            Item.asset_id == asset_id,
            Item.kind != "title",
            or_(
                Item.start_s.is_(None),
                and_(Item.start_s <= last, Item.end_s >= first),
            ),
        )
        .order_by(Item.start_s, Item.id)
        .limit(limit)
    )


def sources_statement() -> Query:
    """Q-status: a handful of rows, one per account."""
    return (
        select(
            Producer.key.label("producer"),
            Producer.name,
            Source.account,
            Source.last_success_at,
            Source.last_attempt_at,
            Source.next_attempt_at,
            Source.failures,
            Source.last_error_code,
            Source.asset_count,
            Source.item_count,
        )
        .join(Producer, Producer.id == Source.producer_id)
        .order_by(Producer.id, Source.account)
    )


def _asset_row(row: Row[Any]) -> AssetRow:
    return AssetRow(
        id=row.asset_id,
        public_id=row.asset_public_id,
        producer=row.producer,
        account=row.account,
        external_id=row.external_id,
        kind=row.asset_kind,
        title=row.title,
        duration_s=row.duration_s,
        captured_at=row.captured_at,
        link=row.link,
    )


def _candidate(row: Row[Any]) -> Candidate:
    return Candidate(
        item_id=row.item_id,
        asset=_asset_row(row),
        kind=row.item_kind,
        start_s=row.start_s,
        end_s=row.end_s,
        speaker=row.speaker,
        person=row.person,
    )


def _item_row(row: Row[Any]) -> ItemRow:
    return ItemRow(
        public_id=row.public_id,
        kind=row.kind,
        start_s=row.start_s,
        end_s=row.end_s,
        text=row.text,
        label=row.label,
        speaker=row.speaker,
    )


def parse_headline(headline: str) -> Snippet:
    """A headline's text and the character ranges between its marks."""
    text: list[str] = []
    marks: list[tuple[int, int]] = []
    opened: int | None = None
    for character in headline:
        if character == MARK_START:
            opened = len(text)
        elif character == MARK_STOP:
            if opened is not None:
                marks.append((opened, len(text)))
            opened = None
        else:
            text.append(character)
    return Snippet("".join(text), tuple(marks))


def whole_words(body: str, snippet: Snippet) -> Snippet:
    """The snippet grown to whole words, or to all of a short text.

    ``ts_headline`` cuts between its own tokens, so it can stop inside a time: "at 11" of 11:05.
    """
    at = body.find(snippet.text)
    if at < 0:
        return snippet
    start, end = at, at + len(snippet.text)
    if len(body) <= WHOLE_BODY_CHARS:
        start, end = 0, len(body)
    while start and not body[start - 1].isspace():
        start -= 1
    while end < len(body) and not body[end].isspace():
        end += 1
    shift = at - start
    return Snippet(body[start:end], tuple((a + shift, b + shift) for a, b in snippet.marks))


class SqlIndexReader:
    """:class:`IndexReader` on one request's session.

    ``embed_model`` names the model that makes the query vectors, once one has been made.
    """

    def __init__(self, session: AsyncSession, embed_model: Callable[[], str | None]) -> None:
        self._session = session
        self._embed_model = embed_model

    async def _rows(self, statement: Query) -> Sequence[Row[Any]]:
        async with self._session.begin():
            return (await self._session.execute(statement)).all()

    async def lexical(self, q: str, filters: SearchFilters, limit: int) -> list[Candidate]:
        """Full-text matches, best first."""
        return [_candidate(row) for row in await self._rows(lexical_statement(q, filters, limit))]

    async def nearest(
        self, vector: Sequence[float], filters: SearchFilters, limit: int
    ) -> list[Candidate]:
        """The items whose vectors are closest, closest first."""
        model = self._embed_model()
        if model is None:
            return []
        statement = nearest_statement(vector, model, filters, limit)
        return [_candidate(row) for row in await self._rows(statement)]

    async def newest(self, words: str, filters: SearchFilters, limit: int) -> list[Candidate]:
        """The newest assets that hold one of the words, newest first."""
        statement = newest_statement(words, filters, limit)
        return [_candidate(row) for row in await self._rows(statement)]

    async def by_external_ids(
        self, producer: ProducerKey, external_ids: Sequence[str], filters: SearchFilters
    ) -> dict[str, AssetRow]:
        """The stored assets behind a producer's live hits."""
        if not external_ids:
            return {}
        rows = await self._rows(external_ids_statement(producer, external_ids, filters))
        return {row.external_id: _asset_row(row) for row in rows}

    async def snippets(self, q: str, item_ids: Sequence[int]) -> dict[int, Snippet]:
        """Snippets of the items of one page."""
        if not item_ids:
            return {}
        rows = await self._rows(snippets_statement(q, item_ids))
        return {row.id: whole_words(row.body, parse_headline(row.headline)) for row in rows}

    async def context(self, windows: Sequence[Window]) -> list[list[ItemRow]]:
        """The items of each window, in one query."""
        found: list[list[ItemRow]] = [[] for _ in windows]
        if windows:
            for row in await self._rows(context_statement(windows, CONTEXT_PER_WINDOW)):
                found[row.position - 1].append(_item_row(row))
        return found

    async def asset(self, public_id: UUID) -> AssetRow | None:
        """One asset by its public id."""
        rows = await self._rows(asset_statement(public_id))
        return _asset_row(rows[0]) if rows else None

    async def items_around(
        self, asset_id: int, *, t: float, span_s: float, limit: int
    ) -> list[ItemRow]:
        """Items near ``t``, in time order."""
        statement = items_around_statement(asset_id, t=t, span_s=span_s, limit=limit)
        return [_item_row(row) for row in await self._rows(statement)]

    async def sources(self) -> list[SourceRow]:
        """Every source."""
        return [SourceRow(**row._asdict()) for row in await self._rows(sources_statement())]
