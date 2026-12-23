"""The portal's index: producers, sources, assets, tracks, items and their vectors.

Revision ID: 0001_portal_index
Revises:
Create Date: 2026-12-23

Self-contained on purpose: the value lists below are frozen with this revision and nothing is
imported from the application. Each index names the query it serves.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql
from sqlalchemy.types import UserDefinedType

revision: str = "0001_portal_index"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ASSET_KINDS = "'recording', 'audio', 'photo', 'video'"
TRACK_KINDS = (
    "'title', 'transcript', 'summary', 'event', 'emotion', 'label', 'caption', 'ocr', "
    "'object', 'face'"
)
PRODUCERS = (
    ("opentranscribe", "OpenTranscribe"),
    ("openaudio", "OpenAudio"),
    ("openprocessor", "OpenProcessor"),
)
SEARCH_EXPRESSION = (
    "setweight(to_tsvector('english', coalesce(label, '') || ' ' || coalesce(speaker, '')), 'A')"
    " || setweight(to_tsvector('english', text), 'B')"
)
TABLES = (
    "sync_run",
    "item_embedding",
    "embed_model",
    "item",
    "track",
    "person",
    "asset",
    "source",
    "producer",
)


class Vector384(UserDefinedType[list[float]]):
    """pgvector's ``vector(384)``."""

    cache_ok = True

    def get_col_spec(self, **_: object) -> str:
        return "VECTOR(384)"


def _key(type_: type[sa.types.TypeEngine[int]] = sa.BigInteger) -> sa.Column[int]:
    return sa.Column("id", type_, sa.Identity(always=True), nullable=False)


def _public_id() -> sa.Column[str]:
    return sa.Column("public_id", sa.Uuid, server_default=sa.text("uuidv7()"), nullable=False)


def _foreign_key(table: str, column: str, target: str, ondelete: str | None) -> sa.Constraint:
    return sa.ForeignKeyConstraint(
        [column],
        [f"{target}.id"],
        name=op.f(f"fk_{table}_{column}_{target}"),
        ondelete=ondelete,
    )


def _timestamp(name: str, *, nullable: bool = True) -> sa.Column[datetime]:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def _count(name: str, type_: type[sa.types.TypeEngine[int]] = sa.Integer) -> sa.Column[int]:
    return sa.Column(name, type_, server_default=sa.text("0"), nullable=False)


def _json(name: str) -> sa.Column[dict[str, object]]:
    return sa.Column(name, postgresql.JSONB, server_default=sa.text("'{}'::jsonb"), nullable=False)


def _create_producers_and_sources() -> None:
    producer = op.create_table(
        "producer",
        _key(sa.SmallInteger),
        sa.Column("key", sa.Text, nullable=False),
        sa.Column("name", sa.Text, nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_producer")),
        sa.UniqueConstraint("key", name=op.f("uq_producer_key")),
        sa.CheckConstraint(
            "key IN ('opentranscribe', 'openaudio', 'openprocessor')",
            name=op.f("ck_producer_key"),
        ),
    )
    op.bulk_insert(producer, [{"key": key, "name": name} for key, name in PRODUCERS])
    # uq_source_producer_id_account: Q-lease, Q-status.
    op.create_table(
        "source",
        _key(sa.SmallInteger),
        sa.Column("producer_id", sa.SmallInteger, nullable=False),
        sa.Column("account", sa.Text, nullable=False),
        _timestamp("last_success_at"),
        _timestamp("last_attempt_at"),
        _timestamp("last_full_at"),
        _json("groups"),
        _count("failures"),
        _timestamp("next_attempt_at"),
        sa.Column("last_error_code", sa.Text),
        sa.Column("lease_owner", sa.Text),
        _timestamp("lease_until"),
        _count("asset_count"),
        _count("item_count", sa.BigInteger),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_source")),
        _foreign_key("source", "producer_id", "producer", None),
        sa.UniqueConstraint("producer_id", "account", name=op.f("uq_source_producer_id_account")),
    )


def _create_assets_and_people() -> None:
    op.create_table(
        "asset",
        _key(),
        _public_id(),
        sa.Column("source_id", sa.SmallInteger, nullable=False),
        sa.Column("external_id", sa.Text, nullable=False),
        sa.Column("group_key", sa.Text, server_default=sa.text("''"), nullable=False),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("title", sa.Text, server_default=sa.text("''"), nullable=False),
        sa.Column("duration_s", sa.Double),
        _timestamp("captured_at"),
        sa.Column("fingerprint", sa.Text, nullable=False),
        _json("link"),
        sa.Column(
            "synced_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_asset")),
        _foreign_key("asset", "source_id", "source", "CASCADE"),
        sa.UniqueConstraint("public_id", name=op.f("uq_asset_public_id")),
        # Q-diff.
        sa.UniqueConstraint(
            "source_id", "external_id", name=op.f("uq_asset_source_id_external_id")
        ),
        sa.CheckConstraint(f"kind IN ({ASSET_KINDS})", name=op.f("ck_asset_kind")),
    )
    # Q-refresh.
    op.create_index(op.f("ix_asset_source_id_synced_at"), "asset", ["source_id", "synced_at"])
    # Date filter of Q-lex and Q-vec.
    op.create_index(
        op.f("ix_asset_captured_at_id"),
        "asset",
        [sa.text("captured_at DESC"), sa.text("id DESC")],
    )
    op.create_table(
        "person",
        _key(),
        _public_id(),
        sa.Column("source_id", sa.SmallInteger, nullable=False),
        sa.Column("external_id", sa.Text, nullable=False),
        sa.Column("name", sa.Text, nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_person")),
        _foreign_key("person", "source_id", "source", "CASCADE"),
        sa.UniqueConstraint("public_id", name=op.f("uq_person_public_id")),
        # Q-people.
        sa.UniqueConstraint(
            "source_id", "external_id", name=op.f("uq_person_source_id_external_id")
        ),
    )


def _create_tracks_and_items() -> None:
    op.create_table(
        "track",
        _key(),
        sa.Column("asset_id", sa.BigInteger, nullable=False),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("model", sa.Text, server_default=sa.text("''"), nullable=False),
        sa.Column("fingerprint", sa.Text, nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_track")),
        _foreign_key("track", "asset_id", "asset", "CASCADE"),
        # Q-replace-track.
        sa.UniqueConstraint("asset_id", "kind", "model", name=op.f("uq_track_asset_id_kind_model")),
        sa.CheckConstraint(f"kind IN ({TRACK_KINDS})", name=op.f("ck_track_kind")),
    )
    op.create_table(
        "item",
        _key(),
        _public_id(),
        sa.Column("track_id", sa.BigInteger, nullable=False),
        sa.Column("asset_id", sa.BigInteger, nullable=False),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("start_s", sa.Double),
        sa.Column("end_s", sa.Double),
        sa.Column("text", sa.Text, server_default=sa.text("''"), nullable=False),
        sa.Column("label", sa.Text),
        sa.Column("speaker", sa.Text),
        sa.Column("person_id", sa.BigInteger),
        sa.Column("confidence", sa.REAL),
        sa.Column("origin", sa.Text, server_default="model", nullable=False),
        sa.Column("needs_embedding", sa.Boolean, server_default=sa.text("true"), nullable=False),
        sa.Column(
            "search",
            postgresql.TSVECTOR,
            sa.Computed(SEARCH_EXPRESSION, persisted=True),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_item")),
        _foreign_key("item", "track_id", "track", "CASCADE"),
        _foreign_key("item", "asset_id", "asset", "CASCADE"),
        _foreign_key("item", "person_id", "person", "SET NULL"),
        sa.UniqueConstraint("public_id", name=op.f("uq_item_public_id")),
        sa.CheckConstraint(f"kind IN ({TRACK_KINDS})", name=op.f("ck_item_kind")),
        sa.CheckConstraint("origin IN ('model', 'edited', 'human')", name=op.f("ck_item_origin")),
        sa.CheckConstraint(
            "(start_s IS NULL AND end_s IS NULL) OR "
            "(start_s IS NOT NULL AND end_s IS NOT NULL AND end_s >= start_s)",
            name=op.f("ck_item_times"),
        ),
    )
    # Q-lex.
    op.create_index(op.f("ix_item_search"), "item", ["search"], postgresql_using="gin")
    # Q-context, Q-replace.
    op.create_index(op.f("ix_item_asset_id_start_s"), "item", ["asset_id", "start_s"])
    # Cascade from track.
    op.create_index(op.f("ix_item_track_id"), "item", ["track_id"])
    # Q-embed.
    op.create_index(
        op.f("ix_item_needs_embedding"),
        "item",
        ["id"],
        postgresql_where=sa.text("needs_embedding"),
    )
    # Q-rename.
    op.create_index(
        op.f("ix_item_person_id"),
        "item",
        ["person_id"],
        postgresql_where=sa.text("person_id IS NOT NULL"),
    )


def _create_vectors_and_runs() -> None:
    op.create_table(
        "embed_model",
        _key(sa.SmallInteger),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("revision", sa.Text, nullable=False),
        sa.Column("dim", sa.Integer, nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_embed_model")),
        sa.UniqueConstraint("name", name=op.f("uq_embed_model_name")),
    )
    op.create_table(
        "item_embedding",
        sa.Column("item_id", sa.BigInteger, autoincrement=False, nullable=False),
        sa.Column("model_id", sa.SmallInteger, nullable=False),
        sa.Column("embedding", Vector384, nullable=False),
        sa.PrimaryKeyConstraint("item_id", name=op.f("pk_item_embedding")),
        _foreign_key("item_embedding", "item_id", "item", "CASCADE"),
        _foreign_key("item_embedding", "model_id", "embed_model", None),
    )
    # Q-vec.
    op.create_index(
        op.f("ix_item_embedding_embedding"),
        "item_embedding",
        ["embedding"],
        postgresql_using="vchordrq",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )
    op.create_table(
        "sync_run",
        _key(),
        sa.Column("source_id", sa.SmallInteger, nullable=False),
        _timestamp("started_at", nullable=False),
        _timestamp("finished_at", nullable=False),
        sa.Column("status", sa.Text, nullable=False),
        _count("seen"),
        _count("changed"),
        _count("deleted"),
        sa.Column("error_code", sa.Text),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sync_run")),
        _foreign_key("sync_run", "source_id", "source", "CASCADE"),
        sa.CheckConstraint("status IN ('ok', 'failed')", name=op.f("ck_sync_run_status")),
    )
    # Q-status.
    op.create_index(
        op.f("ix_sync_run_source_id_started_at"),
        "sync_run",
        ["source_id", sa.text("started_at DESC")],
    )


def upgrade() -> None:
    # vchord brings vector with it.
    op.execute("CREATE EXTENSION IF NOT EXISTS vchord CASCADE")
    _create_producers_and_sources()
    _create_assets_and_people()
    _create_tracks_and_items()
    _create_vectors_and_runs()


def downgrade() -> None:
    for table in TABLES:
        op.drop_table(table)
    op.execute("DROP EXTENSION IF EXISTS vchord")
    op.execute("DROP EXTENSION IF EXISTS vector")
