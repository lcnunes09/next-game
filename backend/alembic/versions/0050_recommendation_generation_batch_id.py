"""track which regeneration a persisted recommendation came from

Revision ID: 0050
Revises: 0049
Create Date: 2026-09-01

GET /recommendations minted a fresh RecommendationDelivered batch_id on
every call, not just on an actual refresh — so viewing the page five
times logged five distinct "batches" for the same unchanged list, giving
every game an identical delivery_count and making the rotation penalty a
uniform, order-preserving no-op. This column lets the read endpoint tell
"this is the same generation I already logged a delivery for" from "this
is genuinely new" and only log once per real regeneration.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0050"
down_revision: Union[str, None] = "0049"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "recommendations",
        sa.Column("generation_batch_id", sa.String(length=36), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("recommendations", "generation_batch_id")
