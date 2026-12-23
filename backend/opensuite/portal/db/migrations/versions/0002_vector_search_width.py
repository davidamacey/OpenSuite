"""Q-vec reranks fewer candidates: the vector index keeps a narrower error bound.

Revision ID: 0002_vector_search_width
Revises: 0001_portal_index
Create Date: 2026-12-23

``epsilon`` is the width of the RaBitQ error bound within which ``vchordrq`` reranks a candidate
with its full vector (default 1.9). VectorChord stores a tuned value on the index itself
(https://vchord.pgsty.com/docs/vchord/usage/fallback-parameters/) and uses 1.4 in its LAION
reference configuration (https://vchord.pgsty.com/docs/vchord/usage/indexing/). On the
benchmark's 1 M random vectors, the hardest case for the bound, it cut the median of Q-vec from
354 ms to 237 ms while 96 % of the 200 nearest stayed (98.6 % at 1.9). A session's own
``vchordrq.epsilon`` still wins. Changing it takes a brief lock and no rebuild.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0002_vector_search_width"
down_revision: str | None = "0001_portal_index"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER INDEX ix_item_embedding_embedding SET (epsilon = 1.4)")


def downgrade() -> None:
    op.execute("ALTER INDEX ix_item_embedding_embedding RESET (epsilon)")
