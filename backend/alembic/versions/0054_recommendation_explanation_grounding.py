"""add explanation_grounding_score to recommendations

Revision ID: 0054
Revises: 0053
Create Date: 2026-09-01

Phase 4 of the recommender overhaul: "Automated explanation grounding
score — every factual claim checked against the database, extending this
week's guards into a measurable number." llm.ollama_client's existing
_strip_cross_attributed_sentences guard (cross-attribution) and the new
_check_numeric_claims guard (unverified rating/hours claims) already
clean explanation_text before it's persisted — this nullable column
records what fraction of the explanation's own sentences survived both
checks unmodified, so the app can report a real number instead of only
ever silently dropping bad sentences.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0054"
down_revision: Union[str, None] = "0053"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("recommendations", sa.Column("explanation_grounding_score", sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column("recommendations", "explanation_grounding_score")
