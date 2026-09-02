"""tag RecommendationDelivered rows with the lane that delivered them

Revision ID: 0058
Revises: 0057
Create Date: 2026-09-02

Continue Playing, Round 3: the lane returned a byte-identical list on every
visit (confirmed live — its score was a deterministic TF-IDF sort of a
closed pool, with a staleness term that saturates at exactly 1.0 for
anything untouched a year or more). The app already has a rotation
mechanism, `_repeat_delivery_penalties`, but it reads "the last 5 delivery
batches for this user" with no notion of which lane wrote them, and the
Continue Playing endpoint never wrote any.

Simply writing Continue Playing rows into that same stream would let its
batches crowd discover/new-releases out of their 5-batch window (and vice
versa). This nullable `context` column lets each lane rotate against its
own history only: legacy rows stay NULL, which is exactly what the three
existing lanes keep reading by default, so their behaviour is unchanged.
No backfill.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0058"
down_revision: Union[str, None] = "0057"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "recommendation_delivered",
        sa.Column("context", sa.String(length=32), nullable=True),
    )
    op.create_index(
        "ix_rec_delivered_user_context",
        "recommendation_delivered",
        ["user_id", "context"],
    )


def downgrade() -> None:
    op.drop_index("ix_rec_delivered_user_context", table_name="recommendation_delivered")
    op.drop_column("recommendation_delivered", "context")
