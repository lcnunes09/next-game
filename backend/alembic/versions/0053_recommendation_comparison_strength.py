"""add comparison_strength/top_similar_game_id to recommendations

Revision ID: 0053
Revises: 0052
Create Date: 2026-09-01

Phase 4 of the recommender overhaul: "Track the weak-comparison rate per
batch." A recommendation's "why you'd like this" explanation cites the
player's most similar owned game — but nothing recorded how GOOD that
citation actually is. These two nullable columns capture, at save time,
which seed game the comparison would cite (top_similar_game_id) and how
strong that comparison is on raw theme overlap (comparison_strength:
strong / weak / ungrounded) — see hybrid.classify_comparison_strength's
own docstring for why raw theme Jaccard, not the blended score
most_similar_seed_games_blended returns for ranking/display, is the axis
that actually discriminates a shallow tag match from a genuinely similar
game.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0053"
down_revision: Union[str, None] = "0052"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("recommendations", sa.Column("comparison_strength", sa.String(length=12), nullable=True))
    op.add_column("recommendations", sa.Column("top_similar_game_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_recommendations_top_similar_game_id",
        "recommendations", "games",
        ["top_similar_game_id"], ["id"],
    )


def downgrade() -> None:
    op.drop_constraint("fk_recommendations_top_similar_game_id", "recommendations", type_="foreignkey")
    op.drop_column("recommendations", "top_similar_game_id")
    op.drop_column("recommendations", "comparison_strength")
