"""OpenPapers is a fifth producer: documents, their passage kinds, and where a passage is.

Revision ID: 0004_openpapers_producer
Revises: 0003_ring_detector_producer
Create Date: 2026-12-23

Expand only: the two new columns are nullable and the value lists grow. The downgrade removes
what was indexed from it: sources go by hand (their key to ``producer`` does not cascade), and
their assets, people and runs go with them.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004_openpapers_producer"
down_revision: str | None = "0003_ring_detector_producer"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen with this revision: (table, constraint, column, before, added).
VALUE_LISTS = (
    (
        "producer",
        "ck_producer_key",
        "key",
        "'opentranscribe', 'openaudio', 'openprocessor', 'ring-detector'",
        "'openpapers'",
    ),
    ("asset", "ck_asset_kind", "kind", "'recording', 'audio', 'photo', 'video'", "'document'"),
    (
        "track",
        "ck_track_kind",
        "kind",
        "'title', 'transcript', 'summary', 'event', 'emotion', 'label', 'caption', 'ocr', "
        "'object', 'face'",
        "'text', 'table', 'email'",
    ),
    (
        "item",
        "ck_item_kind",
        "kind",
        "'title', 'transcript', 'summary', 'event', 'emotion', 'label', 'caption', 'ocr', "
        "'object', 'face'",
        "'text', 'table', 'email'",
    ),
)
# Four numbers from 0 to 1: left, top, right, bottom of the page.
REGION = (
    "region IS NULL OR (array_ndims(region) = 1 AND cardinality(region) = 4 "
    "AND array_position(region, NULL) IS NULL AND 0 <= ALL (region) AND 1 >= ALL (region))"
)


def _allow(table: str, name: str, column: str, values: str) -> None:
    op.drop_constraint(op.f(name), table, type_="check")
    op.create_check_constraint(op.f(name), table, f"{column} IN ({values})")


def upgrade() -> None:
    for table, name, column, before, added in VALUE_LISTS:
        _allow(table, name, column, f"{before}, {added}")
    op.add_column("item", sa.Column("page", sa.SmallInteger(), nullable=True))
    op.add_column("item", sa.Column("region", postgresql.ARRAY(sa.REAL()), nullable=True))
    op.create_check_constraint(op.f("ck_item_region"), "item", REGION)
    op.execute("INSERT INTO producer (key, name) VALUES ('openpapers', 'OpenPapers')")


def downgrade() -> None:
    op.execute(
        "DELETE FROM source WHERE producer_id IN (SELECT id FROM producer WHERE key = 'openpapers')"
    )
    op.execute("DELETE FROM producer WHERE key = 'openpapers'")
    op.drop_constraint(op.f("ck_item_region"), "item", type_="check")
    op.drop_column("item", "region")
    op.drop_column("item", "page")
    for table, name, column, before, _added in VALUE_LISTS:
        _allow(table, name, column, before)
