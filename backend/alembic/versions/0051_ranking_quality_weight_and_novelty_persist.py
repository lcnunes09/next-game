"""add quality_weight to ranking_config and persist novelty/quality scores

Revision ID: 0051
Revises: 0050
Create Date: 2026-09-01

Phase 1 of the recommender overhaul: retires the saturated learned ranker
(outputs ~0.96±0.003 for every candidate — confirmed live, discriminates
nothing) by weight, not by deleting its code — content_weight and
novelty_weight stay, learned_weight drops to 0.0, and a new
quality_weight (IGDB rating with vote-count shrinkage, review sentiment,
length-fit — promoted from the display-only "Strength %" into actual
ranking) takes its place. Re-activating the learned ranker later is a
data change (a new RankingConfig row), not a code change — the same
mechanism this table already existed for.

get_active_ranking_config() only creates a default RankingConfig row when
none is active, so a schema-only migration would silently leave a live
install's old 40/50/10 weights in place with quality_weight defaulting to
0 — the data step below is required, not optional.

novelty_score and quality_prior_score are also added to `recommendations`:
novelty was computed per-candidate and folded into `score` but never
reached the persisted row, so the display layer had no way to show what
actually contributed to the ranking. Both nullable — existing rows
predate this.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0051"
down_revision: Union[str, None] = "0050"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "ranking_config",
        sa.Column("quality_weight", sa.Float(), nullable=False, server_default="0.0"),
    )
    op.add_column("recommendations", sa.Column("novelty_score", sa.Float(), nullable=True))
    op.add_column("recommendations", sa.Column("quality_prior_score", sa.Float(), nullable=True))

    op.execute("UPDATE ranking_config SET is_active = false WHERE is_active = true")
    ranking_config = sa.table(
        "ranking_config",
        sa.column("version", sa.String),
        sa.column("content_weight", sa.Float),
        sa.column("learned_weight", sa.Float),
        sa.column("quality_weight", sa.Float),
        sa.column("novelty_weight", sa.Float),
        sa.column("is_active", sa.Boolean),
        sa.column("created_by", sa.String),
        sa.column("notes", sa.Text),
    )
    op.bulk_insert(
        ranking_config,
        [
            {
                "version": "v2.0.0",
                "content_weight": 0.60,
                "learned_weight": 0.0,
                "quality_weight": 0.30,
                "novelty_weight": 0.10,
                "is_active": True,
                "created_by": "system",
                "notes": (
                    "Phase 1: retires the saturated learned ranker (weight -> 0) "
                    "in favor of a quality prior (IGDB rating w/ vote-count "
                    "shrinkage, sentiment, length-fit)."
                ),
            }
        ],
    )


def downgrade() -> None:
    op.execute("DELETE FROM ranking_config WHERE version = 'v2.0.0'")
    op.execute(
        "UPDATE ranking_config SET is_active = true WHERE version = 'v1.0.0'"
    )
    op.drop_column("recommendations", "quality_prior_score")
    op.drop_column("recommendations", "novelty_score")
    op.drop_column("ranking_config", "quality_weight")
