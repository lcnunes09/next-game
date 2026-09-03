"""add performance indexes for catalog browsing, candidate filtering, and delivered-batch lookups

Revision ID: 0059
Revises: 0058
Create Date: 2026-09-03

Additive-only, fully reversible — no query behavior changes, just faster
plans for queries this codebase already runs on every request:

- `(release_year, igdb_rating)` composite on `games`, matching
  catalog.py's own `.order_by(Game.release_year.desc().nullslast(),
  Game.igdb_rating.desc().nullslast())` exactly.
- Plain indexes on `igdb_enriched_at` and `category` — both are repeated
  filter predicates in every discover/subscription/new-releases candidate
  query in recommender/hybrid.py (`igdb_enriched_at.isnot(None)`,
  `category == 0` or `category IS NULL`).
- A `pg_trgm` GIN index on `games.name` — catalog.py's search does
  `Game.name.ilike(f"%{search}%")` (leading wildcard), which only trigram
  indexing can accelerate; a plain btree index would never be used by
  that query shape. Needs `pg_trgm` created first (confirmed the app's
  own DB user has the privilege to do so).
- `(user_id, recommendation_batch_id)` composite on
  `recommendation_delivered`, matching the repeated paired-equality filter
  used everywhere a delivered_id is looked up for a just-minted batch
  (api/recommendations.py, recommender/hybrid.py) — `user_id` and
  `recommendation_batch_id` already each have their own single-column
  index, but not this exact pair together.
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0059"
down_revision: Union[str, None] = "0058"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index(
        "ix_games_release_year_igdb_rating",
        "games",
        ["release_year", "igdb_rating"],
    )
    op.create_index("ix_games_igdb_enriched_at", "games", ["igdb_enriched_at"])
    op.create_index("ix_games_category", "games", ["category"])

    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.execute("CREATE INDEX ix_games_name_trgm ON games USING gin (name gin_trgm_ops)")

    op.create_index(
        "ix_rec_delivered_user_batch",
        "recommendation_delivered",
        ["user_id", "recommendation_batch_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_rec_delivered_user_batch", table_name="recommendation_delivered")
    op.execute("DROP INDEX IF EXISTS ix_games_name_trgm")
    op.drop_index("ix_games_category", table_name="games")
    op.drop_index("ix_games_igdb_enriched_at", table_name="games")
    op.drop_index("ix_games_release_year_igdb_rating", table_name="games")
