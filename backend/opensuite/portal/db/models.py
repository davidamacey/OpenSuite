"""The index's tables. Integer identity keys inside; ``public_id`` is what leaves the backend.

Every change here comes with a revision in ``migrations/versions`` in the same commit.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, ClassVar

from pgvector.sqlalchemy import VECTOR
from sqlalchemy import (
    REAL,
    BigInteger,
    CheckConstraint,
    Computed,
    DateTime,
    Double,
    ForeignKey,
    Identity,
    Index,
    MetaData,
    SmallInteger,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy import (
    text as sql,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

EMBEDDING_DIM = 384
NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}
SEARCH_EXPRESSION = (
    "setweight(to_tsvector('english', coalesce(label, '') || ' ' || coalesce(speaker, '')), 'A')"
    " || setweight(to_tsvector('english', text), 'B')"
)

_PRODUCER_KEYS = "'opentranscribe', 'openaudio', 'openprocessor', 'ring-detector', 'openpapers'"
_ASSET_KINDS = "'recording', 'audio', 'photo', 'video', 'document'"
_TRACK_KINDS = (
    "'title', 'transcript', 'summary', 'event', 'emotion', 'label', 'caption', 'ocr', "
    "'object', 'face', 'text', 'table', 'email'"
)


class Base(DeclarativeBase):
    """Declarative base with the naming convention the migrations follow."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    type_annotation_map: ClassVar[dict[Any, Any]] = {
        str: Text,
        datetime: DateTime(timezone=True),
        float: Double,
    }


def _key() -> Mapped[int]:
    return mapped_column(BigInteger, Identity(always=True), primary_key=True)


def _small_key() -> Mapped[int]:
    return mapped_column(SmallInteger, Identity(always=True), primary_key=True)


def _public_id() -> Mapped[uuid.UUID]:
    return mapped_column(server_default=func.uuidv7(), unique=True)


class Producer(Base):
    """One of the apps."""

    __tablename__ = "producer"
    __table_args__ = (CheckConstraint(f"key IN ({_PRODUCER_KEYS})", name="key"),)

    id: Mapped[int] = _small_key()
    key: Mapped[str] = mapped_column(unique=True)
    name: Mapped[str]


class Source(Base):
    """One account of a producer, with the state of its synchronisation."""

    __tablename__ = "source"
    __table_args__ = (UniqueConstraint("producer_id", "account"),)

    id: Mapped[int] = _small_key()
    producer_id: Mapped[int] = mapped_column(SmallInteger, ForeignKey("producer.id"))
    account: Mapped[str]
    last_success_at: Mapped[datetime | None]
    last_attempt_at: Mapped[datetime | None]
    last_full_at: Mapped[datetime | None]
    groups: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=sql("'{}'::jsonb"))
    failures: Mapped[int] = mapped_column(server_default=sql("0"))
    next_attempt_at: Mapped[datetime | None]
    last_error_code: Mapped[str | None]
    lease_owner: Mapped[str | None]
    lease_until: Mapped[datetime | None]
    asset_count: Mapped[int] = mapped_column(server_default=sql("0"))
    item_count: Mapped[int] = mapped_column(BigInteger, server_default=sql("0"))


class Asset(Base):
    """A recording, sound, photo or video of one source."""

    __tablename__ = "asset"
    __table_args__ = (
        UniqueConstraint("source_id", "external_id"),
        CheckConstraint(f"kind IN ({_ASSET_KINDS})", name="kind"),
        Index("ix_asset_source_id_synced_at", "source_id", "synced_at"),
        Index("ix_asset_captured_at_id", sql("captured_at DESC"), sql("id DESC")),
    )

    id: Mapped[int] = _key()
    public_id: Mapped[uuid.UUID] = _public_id()
    source_id: Mapped[int] = mapped_column(
        SmallInteger, ForeignKey("source.id", ondelete="CASCADE")
    )
    external_id: Mapped[str]
    group_key: Mapped[str] = mapped_column(server_default=sql("''"))
    kind: Mapped[str]
    title: Mapped[str] = mapped_column(server_default=sql("''"))
    duration_s: Mapped[float | None]
    captured_at: Mapped[datetime | None]
    fingerprint: Mapped[str]
    link: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=sql("'{}'::jsonb"))
    synced_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Person(Base):
    """A person a producer has named."""

    __tablename__ = "person"
    __table_args__ = (UniqueConstraint("source_id", "external_id"),)

    id: Mapped[int] = _key()
    public_id: Mapped[uuid.UUID] = _public_id()
    source_id: Mapped[int] = mapped_column(
        SmallInteger, ForeignKey("source.id", ondelete="CASCADE")
    )
    external_id: Mapped[str]
    name: Mapped[str]


class Track(Base):
    """The items of one kind from one model in one asset; replaced as a whole."""

    __tablename__ = "track"
    __table_args__ = (
        UniqueConstraint("asset_id", "kind", "model"),
        CheckConstraint(f"kind IN ({_TRACK_KINDS})", name="kind"),
    )

    id: Mapped[int] = _key()
    asset_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("asset.id", ondelete="CASCADE"))
    kind: Mapped[str]
    model: Mapped[str] = mapped_column(server_default=sql("''"))
    fingerprint: Mapped[str]


class Item(Base):
    """One searchable line, label, face or title."""

    __tablename__ = "item"
    __table_args__ = (
        CheckConstraint(f"kind IN ({_TRACK_KINDS})", name="kind"),
        CheckConstraint("origin IN ('model', 'edited', 'human')", name="origin"),
        CheckConstraint(
            "(start_s IS NULL AND end_s IS NULL) OR "
            "(start_s IS NOT NULL AND end_s IS NOT NULL AND end_s >= start_s)",
            name="times",
        ),
        CheckConstraint(
            "region IS NULL OR (array_ndims(region) = 1 AND cardinality(region) = 4 "
            "AND array_position(region, NULL) IS NULL "
            "AND 0 <= ALL (region) AND 1 >= ALL (region))",
            name="region",
        ),
        Index("ix_item_search", "search", postgresql_using="gin"),
        Index("ix_item_asset_id_start_s", "asset_id", "start_s"),
        Index("ix_item_track_id", "track_id"),
        Index("ix_item_needs_embedding", "id", postgresql_where=sql("needs_embedding")),
        Index("ix_item_person_id", "person_id", postgresql_where=sql("person_id IS NOT NULL")),
    )

    id: Mapped[int] = _key()
    public_id: Mapped[uuid.UUID] = _public_id()
    track_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("track.id", ondelete="CASCADE"))
    asset_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("asset.id", ondelete="CASCADE"))
    kind: Mapped[str]
    start_s: Mapped[float | None]
    end_s: Mapped[float | None]
    # A passage of a document: its page, and left, top, right, bottom on it (0 to 1).
    page: Mapped[int | None] = mapped_column(SmallInteger)
    region: Mapped[list[float] | None] = mapped_column(ARRAY(REAL))
    text: Mapped[str] = mapped_column(server_default=sql("''"))
    label: Mapped[str | None]
    speaker: Mapped[str | None]
    person_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("person.id", ondelete="SET NULL")
    )
    confidence: Mapped[float | None] = mapped_column(REAL)
    origin: Mapped[str] = mapped_column(server_default="model")
    needs_embedding: Mapped[bool] = mapped_column(server_default=sql("true"))
    search: Mapped[str] = mapped_column(
        TSVECTOR, Computed(SEARCH_EXPRESSION, persisted=True), nullable=False, deferred=True
    )


class EmbedModel(Base):
    """A text embedding model that has written vectors."""

    __tablename__ = "embed_model"

    id: Mapped[int] = _small_key()
    name: Mapped[str] = mapped_column(unique=True)
    revision: Mapped[str]
    dim: Mapped[int]


class ItemEmbedding(Base):
    """The vector of one item."""

    __tablename__ = "item_embedding"
    __table_args__ = (
        Index(
            "ix_item_embedding_embedding",
            "embedding",
            postgresql_using="vchordrq",
            postgresql_ops={"embedding": "vector_cosine_ops"},
            # Migration 0002: the error bound within which candidates are reranked.
            postgresql_with={"epsilon": 1.4},
        ),
    )

    item_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("item.id", ondelete="CASCADE"), primary_key=True, autoincrement=False
    )
    model_id: Mapped[int] = mapped_column(SmallInteger, ForeignKey("embed_model.id"))
    embedding: Mapped[list[float]] = mapped_column(VECTOR(EMBEDDING_DIM))


class SyncRun(Base):
    """One finished pass over a source."""

    __tablename__ = "sync_run"
    __table_args__ = (
        CheckConstraint("status IN ('ok', 'failed')", name="status"),
        Index("ix_sync_run_source_id_started_at", "source_id", sql("started_at DESC")),
    )

    id: Mapped[int] = _key()
    source_id: Mapped[int] = mapped_column(
        SmallInteger, ForeignKey("source.id", ondelete="CASCADE")
    )
    started_at: Mapped[datetime]
    finished_at: Mapped[datetime]
    status: Mapped[str]
    seen: Mapped[int] = mapped_column(server_default=sql("0"))
    changed: Mapped[int] = mapped_column(server_default=sql("0"))
    deleted: Mapped[int] = mapped_column(server_default=sql("0"))
    error_code: Mapped[str | None]
