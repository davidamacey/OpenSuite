"""What synchronisation and embedding write. Implements :class:`~.IndexWriter`.

Every method is one transaction (deletes: one per batch). Rows are read and written by set. A
statement that a query-plan test explains is built by a ``*_statement`` function.

Each ``name@revision`` of an embedding model is a row of ``embed_model``, and each vector points at
the row of the model that made it.

``source.id`` and ``embed_model.id`` are ``smallint``: an ``INSERT ... ON CONFLICT`` uses up an
identity value even when it inserts nothing, so those two rows are read first and inserted only
when missing.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import timedelta
from itertools import batched
from typing import Any

from sqlalchemy import (
    Delete,
    Select,
    Text,
    Update,
    all_,
    any_,
    case,
    delete,
    func,
    insert,
    literal,
    or_,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import insert as upsert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import InstrumentedAttribute
from sqlalchemy.sql.dml import ReturningUpdate
from sqlalchemy.sql.elements import BindParameter, ColumnElement

from ..db.models import Asset, EmbedModel, Item, ItemEmbedding, Person, Producer, Source, SyncRun
from ..db.models import Track as TrackRow
from ..producers.models import AssetDoc, AssetRef, ItemDoc, PersonDoc, ProducerKey
from ..sync.backoff import backoff_seconds
from ..sync.planner import trips_delete_guard
from . import DeleteGuardError, PassResult, PendingText, SourceCursor

MAX_TEXT_CHARS = 100_000  # keeps a row well under PostgreSQL's tsvector limit
MAX_NAME_CHARS = 500
MAX_EMBED_CHARS = 4_000  # more than the model's 512 tokens of English
DELETE_BATCH = 500
TITLE_KIND = "title"


@dataclass(frozen=True)
class _Track:
    """A track as it should be stored: its content hash and item rows without keys."""

    fingerprint: str
    items: list[dict[str, Any]]


def _array(column: InstrumentedAttribute[Any], values: Collection[Any]) -> BindParameter[Any]:
    """One bound array parameter, however many values."""
    return literal(list(values), ARRAY(column.type))


def _in(column: InstrumentedAttribute[Any], values: Collection[Any]) -> ColumnElement[bool]:
    return column == any_(_array(column, values))


def _clean(value: str, limit: int) -> str:
    """PostgreSQL text holds no NUL."""
    return value.replace("\x00", "")[:limit]


# --- statements a plan test explains -------------------------------------------------------------


def fingerprints_statement(source_id: int, external_ids: Sequence[str]) -> Select[str, str]:
    """Q-diff: ``uq_asset_source_id_external_id``."""
    return select(Asset.external_id, Asset.fingerprint).where(
        Asset.source_id == source_id, _in(Asset.external_id, external_ids)
    )


def stalest_statement(source_id: int, limit: int) -> Select[str, str, str, str]:
    """Q-refresh: ``ix_asset_source_id_synced_at``."""
    return (
        select(Asset.external_id, Asset.kind, Asset.fingerprint, Asset.group_key)
        .where(Asset.source_id == source_id)
        .order_by(Asset.synced_at)
        .limit(limit)
    )


def asset_count_statement(source_id: int) -> Select[int]:
    """``uq_asset_source_id_external_id``."""
    return select(func.count()).select_from(Asset).where(Asset.source_id == source_id)


def doomed_statement(
    source_id: int, seen: Collection[str], skipped_groups: Collection[str]
) -> Select[int]:
    """The source's assets that were not listed; reads the source through its unique index."""
    return select(Asset.id).where(
        Asset.source_id == source_id,
        Asset.external_id != all_(_array(Asset.external_id, seen)),
        Asset.group_key != all_(_array(Asset.group_key, skipped_groups)),
    )


def item_count_statement(asset_ids: Sequence[int]) -> Select[int]:
    """``ix_item_asset_id_start_s``."""
    return select(func.count()).select_from(Item).where(_in(Item.asset_id, asset_ids))


def relabel_statement(source_id: int, external_ids: Sequence[str]) -> Update:
    """Q-rename: ``ix_item_person_id``."""
    return (
        update(Item)
        .where(
            Item.person_id == Person.id,
            Person.source_id == source_id,
            _in(Person.external_id, external_ids),
        )
        .values(
            speaker=Person.name,
            # A face's label is the person's name.
            label=case((Item.kind == "face", Person.name), else_=Item.label),
            needs_embedding=True,
        )
        .execution_options(synchronize_session=False)
    )


def pending_statement(limit: int) -> Select[int, str]:
    """Q-embed: the partial index ``ix_item_needs_embedding``."""
    # A face's speaker repeats its label.
    # concat_ws skips NULLs only, so an empty text would leave a trailing space.
    text = func.concat_ws(
        " ",
        func.nullif(Item.label, ""),
        func.nullif(Item.speaker, Item.label),
        func.nullif(Item.text, ""),
    )
    return (
        select(Item.id, func.left(text, MAX_EMBED_CHARS))
        .where(Item.needs_embedding)
        .order_by(Item.id)
        .limit(limit)
    )


def prune_statement(older_than_days: int) -> Delete:
    """``ix_sync_run_source_id_started_at``, source by source."""
    return (
        delete(SyncRun)
        .where(
            SyncRun.source_id == Source.id,
            SyncRun.started_at < func.now() - timedelta(days=older_than_days),
        )
        .execution_options(synchronize_session=False)
    )


def _model_name(model: str, revision: str) -> str:
    """``embed_model.name`` is unique, so a new revision is a new row."""
    return f"{model}@{revision}"


def other_models_statement(model: str, revision: str) -> Select[int]:
    """The other models that may still own vectors; ``embed_model`` holds a few rows."""
    return select(EmbedModel.id).where(EmbedModel.name != _model_name(model, revision))


def vector_page_statement(after: int, limit: int) -> Select[int, int]:
    """``pk_item_embedding``, walked by key."""
    return (
        select(ItemEmbedding.item_id, ItemEmbedding.model_id)
        .where(ItemEmbedding.item_id > after)
        .order_by(ItemEmbedding.item_id)
        .limit(limit)
    )


def remark_statement(item_ids: Sequence[int]) -> ReturningUpdate[int]:
    """``pk_item``."""
    return (
        update(Item)
        .where(_in(Item.id, item_ids), ~Item.needs_embedding)
        .values(needs_embedding=True)
        .returning(Item.id)
        .execution_options(synchronize_session=False)
    )


# --- parts of saving an asset --------------------------------------------------------------------


def _item_row(kind: str, item: ItemDoc, person: tuple[int, str] | None) -> dict[str, Any]:
    speaker = item.speaker or (person[1] if person else None)
    return {
        "kind": kind,
        "start_s": item.start_s,
        "end_s": item.end_s,
        "text": _clean(item.text, MAX_TEXT_CHARS),
        "label": _clean(item.label, MAX_NAME_CHARS) if item.label else None,
        "speaker": _clean(speaker, MAX_NAME_CHARS) if speaker else None,
        "person_id": person[0] if person else None,
        "confidence": item.confidence,
        "origin": item.origin,
    }


def _track(kind: str, items: Sequence[ItemDoc], people: dict[str, tuple[int, str]]) -> _Track:
    found = [people.get(item.person_external_id or "") for item in items]
    # What the producer said and who it resolved to; a rename alone replaces nothing.
    content = sorted(
        json.dumps([item.model_dump(), person[0] if person else None], sort_keys=True)
        for item, person in zip(items, found, strict=True)
    )
    return _Track(
        fingerprint=hashlib.sha256("\n".join(content).encode()).hexdigest(),
        items=[_item_row(kind, item, person) for item, person in zip(items, found, strict=True)],
    )


def _wanted_tracks(
    doc: AssetDoc, people: dict[str, tuple[int, str]]
) -> dict[tuple[str, str], _Track]:
    wanted: dict[tuple[str, str], _Track] = {
        (str(track.kind), track.model): _track(track.kind, track.items, people)
        for track in doc.tracks
    }
    if doc.title:
        wanted[TITLE_KIND, ""] = _track(TITLE_KIND, [ItemDoc(text=doc.title)], {})
    return wanted


async def _people_of(
    session: AsyncSession, source_id: int, doc: AssetDoc
) -> dict[str, tuple[int, str]]:
    """Key and name of every stored person the asset's items mention."""
    mentioned = {
        item.person_external_id
        for track in doc.tracks
        for item in track.items
        if item.person_external_id
    }
    if not mentioned:
        return {}
    rows = await session.execute(
        select(Person.external_id, Person.id, Person.name).where(
            Person.source_id == source_id, _in(Person.external_id, sorted(mentioned))
        )
    )
    return {external_id: (key, name) for external_id, key, name in rows}


async def _upsert_asset(session: AsyncSession, source_id: int, ref: AssetRef, doc: AssetDoc) -> int:
    values = {
        "group_key": ref.group,
        "kind": doc.kind,
        "title": _clean(doc.title, MAX_NAME_CHARS),
        "duration_s": doc.duration_s,
        "captured_at": doc.captured_at,
        "fingerprint": ref.fingerprint,
        "link": doc.link,
        "synced_at": func.now(),
    }
    statement = (
        upsert(Asset)
        .values(source_id=source_id, external_id=ref.external_id, **values)
        .on_conflict_do_update(index_elements=[Asset.source_id, Asset.external_id], set_=values)
        .returning(Asset.id)
    )
    return (await session.execute(statement)).scalar_one()


async def _replace_tracks(
    session: AsyncSession, asset_id: int, wanted: dict[tuple[str, str], _Track]
) -> tuple[int, int]:
    """Replace the tracks whose content differs; returns items added and removed."""
    stored = await session.execute(
        select(TrackRow.id, TrackRow.kind, TrackRow.model, TrackRow.fingerprint).where(
            TrackRow.asset_id == asset_id
        )
    )
    kept: set[tuple[str, str]] = set()
    stale: list[int] = []
    for key, kind, model, fingerprint in stored:
        new = wanted.get((kind, model))
        if new and new.fingerprint == fingerprint:
            kept.add((kind, model))
        else:
            stale.append(key)

    removed = 0
    if stale:
        counted = select(func.count()).select_from(Item).where(_in(Item.track_id, stale))
        removed = (await session.execute(counted)).scalar_one()
        gone = delete(TrackRow).where(_in(TrackRow.id, stale))
        await session.execute(gone.execution_options(synchronize_session=False))

    fresh = {name: track for name, track in wanted.items() if name not in kept}
    if not fresh:
        return 0, removed
    made = await session.execute(
        insert(TrackRow)
        .values(
            [
                {"asset_id": asset_id, "kind": kind, "model": model, "fingerprint": t.fingerprint}
                for (kind, model), t in fresh.items()
            ]
        )
        .returning(TrackRow.id, TrackRow.kind, TrackRow.model)
    )
    items = [
        row | {"track_id": key, "asset_id": asset_id}
        for key, kind, model in made
        for row in fresh[kind, model].items
    ]
    if items:
        # The ORM's bulk insert: batched by the driver, one batch whatever columns are NULL.
        await session.execute(insert(Item).execution_options(render_nulls=True), items)
    return len(items), removed


def _count(source_id: int, *, assets: int, items: int) -> Update:
    return (
        update(Source)
        .where(Source.id == source_id)
        .values(asset_count=Source.asset_count + assets, item_count=Source.item_count + items)
    )


async def _model_key(session: AsyncSession, model: str, revision: str, dim: int) -> int:
    name = _model_name(model, revision)
    found = select(EmbedModel.id).where(EmbedModel.name == name)
    key = (await session.execute(found)).scalar_one_or_none()
    if key is None:
        await session.execute(
            upsert(EmbedModel)
            .values(name=name, revision=revision, dim=dim)
            .on_conflict_do_nothing(index_elements=[EmbedModel.name])
        )
        key = (await session.execute(found)).scalar_one()
    return key


class PostgresIndexWriter:
    """The index in PostgreSQL."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession], *, delete_floor: int) -> None:
        self._sessions = sessions
        self.delete_floor = delete_floor

    async def ensure_source(self, producer: ProducerKey, account: str) -> SourceCursor:
        """The source's row, created when it is new."""
        found = (
            select(Source.id, Source.last_full_at, Source.groups)
            .join(Producer, Producer.id == Source.producer_id)
            .where(Producer.key == producer, Source.account == account)
        )
        async with self._sessions.begin() as session:
            row = (await session.execute(found)).one_or_none()
            if row is None:
                of_producer = select(Producer.id, literal(account, Text)).where(
                    Producer.key == producer
                )
                await session.execute(
                    upsert(Source)
                    .from_select(["producer_id", "account"], of_producer)
                    .on_conflict_do_nothing(index_elements=[Source.producer_id, Source.account])
                )
                row = (await session.execute(found)).one()
        return SourceCursor(source_id=row.id, last_full_at=row.last_full_at, groups=row.groups)

    async def take_lease(self, source_id: int, owner: str, ttl_s: int) -> bool:
        """Claim the source; False when another has it or it is backing off."""
        statement = (
            update(Source)
            .where(
                Source.id == source_id,
                or_(Source.lease_until.is_(None), Source.lease_until < func.now()),
                or_(Source.next_attempt_at.is_(None), Source.next_attempt_at <= func.now()),
            )
            .values(
                lease_owner=owner,
                lease_until=func.now() + timedelta(seconds=ttl_s),
                last_attempt_at=func.now(),
            )
            .returning(Source.id)
        )
        async with self._sessions.begin() as session:
            return (await session.execute(statement)).one_or_none() is not None

    async def finish_pass(
        self, source_id: int, owner: str, result: PassResult, *, backoff_cap_s: float
    ) -> None:
        """Record the run; if the lease is still ours, set the next attempt and release it."""
        async with self._sessions.begin() as session:
            locked = select(Source.failures, Source.lease_owner).where(Source.id == source_id)
            row = (await session.execute(locked.with_for_update())).one()
            await session.execute(
                insert(SyncRun).values(
                    source_id=source_id,
                    started_at=result.started_at,
                    finished_at=func.now(),
                    status="ok" if result.error_code is None else "failed",
                    seen=result.seen,
                    changed=result.changed,
                    deleted=result.deleted,
                    error_code=result.error_code,
                )
            )
            if row.lease_owner != owner:
                return
            values: dict[str, Any] = {
                "lease_owner": None,
                "lease_until": None,
                "last_error_code": result.error_code,
            }
            if result.error_code is None:
                values |= {"failures": 0, "next_attempt_at": None, "last_success_at": func.now()}
                if result.full:
                    values["last_full_at"] = result.started_at
                # Empty after a partial pass, so the next one lists every group.
                values["groups"] = dict(result.groups)
            else:
                wait = result.retry_after_s
                if wait is None:
                    wait = backoff_seconds(row.failures + 1, cap_s=backoff_cap_s)
                values |= {
                    "failures": row.failures + 1,
                    "next_attempt_at": func.now() + timedelta(seconds=wait),
                }
            await session.execute(update(Source).where(Source.id == source_id).values(values))

    async def upsert_people(self, source_id: int, people: Sequence[PersonDoc]) -> int:
        """Store new and renamed people; returns how many were renamed."""
        names = {p.external_id: _clean(p.name, MAX_NAME_CHARS) for p in people}
        if not names:
            return 0
        async with self._sessions.begin() as session:
            found = await session.execute(
                select(Person.external_id, Person.name).where(
                    Person.source_id == source_id, _in(Person.external_id, list(names))
                )
            )
            stored = {external_id: name for external_id, name in found}
            differing = [
                {"source_id": source_id, "external_id": external_id, "name": name}
                for external_id, name in names.items()
                if stored.get(external_id) != name
            ]
            if differing:
                statement = upsert(Person).values(differing)
                await session.execute(
                    statement.on_conflict_do_update(
                        index_elements=[Person.source_id, Person.external_id],
                        set_={"name": statement.excluded.name},
                    )
                )
            renamed = [row["external_id"] for row in differing if row["external_id"] in stored]
            if renamed:
                await session.execute(relabel_statement(source_id, renamed))
        return len(renamed)

    async def fingerprints(self, source_id: int, external_ids: Sequence[str]) -> dict[str, str]:
        """The stored fingerprint of each of these assets that is known."""
        async with self._sessions() as session:
            found = await session.execute(fingerprints_statement(source_id, external_ids))
            return {external_id: fingerprint for external_id, fingerprint in found}

    async def save_asset(self, source_id: int, ref: AssetRef, doc: AssetDoc) -> None:
        """One transaction: the asset, its title item and every track that changed."""
        known = select(Asset.id).where(
            Asset.source_id == source_id, Asset.external_id == ref.external_id
        )
        async with self._sessions.begin() as session:
            existed = (await session.execute(known)).one_or_none() is not None
            asset_id = await _upsert_asset(session, source_id, ref, doc)
            people = await _people_of(session, source_id, doc)
            added, removed = await _replace_tracks(session, asset_id, _wanted_tracks(doc, people))
            await session.execute(
                _count(source_id, assets=0 if existed else 1, items=added - removed)
            )

    async def stalest(self, source_id: int, limit: int) -> list[AssetRef]:
        """The assets fetched longest ago, as references built from their rows."""
        async with self._sessions() as session:
            found = await session.execute(stalest_statement(source_id, limit))
            return [
                AssetRef(external_id=external_id, kind=kind, fingerprint=fingerprint, group=group)
                for external_id, kind, fingerprint, group in found
            ]

    async def delete_unseen(
        self,
        source_id: int,
        *,
        seen: Collection[str],
        skipped_groups: Collection[str],
        max_fraction: float,
    ) -> int:
        """Delete what a complete enumeration did not list.

        Raises:
            DeleteGuardError: that would be more than ``max_fraction`` of the source's assets
                and more than ``delete_floor`` of them.
        """
        async with self._sessions() as session:
            total = (await session.execute(asset_count_statement(source_id))).scalar_one()
            doomed = list(await session.scalars(doomed_statement(source_id, seen, skipped_groups)))
        if trips_delete_guard(
            len(doomed), total, max_fraction=max_fraction, floor=self.delete_floor
        ):
            raise DeleteGuardError(f"{len(doomed)} of {total} assets are no longer listed")
        for batch in batched(doomed, DELETE_BATCH):
            async with self._sessions.begin() as session:
                items = (await session.execute(item_count_statement(batch))).scalar_one()
                gone = delete(Asset).where(_in(Asset.id, batch))
                await session.execute(gone.execution_options(synchronize_session=False))
                await session.execute(_count(source_id, assets=-len(batch), items=-items))
        return len(doomed)

    async def pending_embeddings(self, limit: int) -> list[PendingText]:
        """Items that need a vector."""
        async with self._sessions() as session:
            found = await session.execute(pending_statement(limit))
            return [PendingText(item_id, text) for item_id, text in found]

    async def save_embeddings(
        self, *, model: str, revision: str, dim: int, vectors: Sequence[tuple[int, list[float]]]
    ) -> None:
        """Store vectors by item key and clear their marks; vanished items are passed over."""
        by_item = dict(vectors)
        if not by_item:
            return
        async with self._sessions.begin() as session:
            model_id = await _model_key(session, model, revision, dim)
            # Locked so that none can be deleted before its vector is in.
            locked = select(Item.id).where(_in(Item.id, sorted(by_item))).order_by(Item.id)
            alive = list(await session.scalars(locked.with_for_update(key_share=True)))
            if not alive:
                return
            statement = upsert(ItemEmbedding).values(
                [{"item_id": key, "model_id": model_id, "embedding": by_item[key]} for key in alive]
            )
            await session.execute(
                statement.on_conflict_do_update(
                    index_elements=[ItemEmbedding.item_id],
                    set_={
                        "model_id": statement.excluded.model_id,
                        "embedding": statement.excluded.embedding,
                    },
                )
            )
            await session.execute(
                update(Item)
                .where(_in(Item.id, alive))
                .values(needs_embedding=False)
                .execution_options(synchronize_session=False)
            )

    async def has_outdated_vectors(self, *, model: str, revision: str) -> bool:
        """Whether another model may still own vectors."""
        async with self._sessions() as session:
            found = await session.execute(other_models_statement(model, revision).limit(1))
            return found.first() is not None

    async def mark_outdated_vectors(self, *, model: str, revision: str, batch: int) -> int:
        """Mark the items with another model's vector for embedding; returns how many were new.

        ``batch`` vectors are read per transaction. The old vectors stay until they are replaced.
        The other models' rows go once none of their vectors is left; until then they show that
        there is work, so a run that was cut short is taken up again.
        """
        async with self._sessions() as session:
            others = set(await session.scalars(other_models_statement(model, revision)))
        if not others:
            return 0
        marked = after = 0
        left = False
        while True:
            async with self._sessions.begin() as session:
                page = (await session.execute(vector_page_statement(after, batch))).all()
                stale = [item_id for item_id, model_id in page if model_id in others]
                if stale:
                    marked += len((await session.execute(remark_statement(stale))).all())
            if not page:
                break
            left = left or bool(stale)
            after = page[-1][0]
        if not left:
            gone = delete(EmbedModel).where(_in(EmbedModel.id, others))
            async with self._sessions.begin() as session:
                await session.execute(gone.execution_options(synchronize_session=False))
        return marked

    async def prune_runs(self, older_than_days: int) -> int:
        """Delete old run records."""
        statement = prune_statement(older_than_days).returning(SyncRun.id)
        async with self._sessions.begin() as session:
            return len((await session.execute(statement)).all())
