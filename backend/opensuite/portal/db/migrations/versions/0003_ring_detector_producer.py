"""The ring detector is a fourth producer.

Revision ID: 0003_ring_detector_producer
Revises: 0002_vector_search_width
Create Date: 2026-12-23

The downgrade removes what was indexed from it: sources go by hand (their key to ``producer`` does
not cascade), and their assets, people and runs go with them.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0003_ring_detector_producer"
down_revision: str | None = "0002_vector_search_width"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen with this revision.
BEFORE = "key IN ('opentranscribe', 'openaudio', 'openprocessor')"
AFTER = "key IN ('opentranscribe', 'openaudio', 'openprocessor', 'ring-detector')"


def _allow(condition: str) -> None:
    op.drop_constraint(op.f("ck_producer_key"), "producer", type_="check")
    op.create_check_constraint(op.f("ck_producer_key"), "producer", condition)


def upgrade() -> None:
    _allow(AFTER)
    op.execute("INSERT INTO producer (key, name) VALUES ('ring-detector', 'Ring Detector')")


def downgrade() -> None:
    op.execute(
        "DELETE FROM source WHERE producer_id IN "
        "(SELECT id FROM producer WHERE key = 'ring-detector')"
    )
    op.execute("DELETE FROM producer WHERE key = 'ring-detector'")
    _allow(BEFORE)
