"""add game_reviews table

Revision ID: 0005
Revises: 0004
Create Date: 2026-03-08
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.engine.reflection import Inspector

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()
    inspector = Inspector.from_engine(conn)
    if "game_reviews" in inspector.get_table_names():
        return

    op.create_table(
        "game_reviews",
        sa.Column("id", sa.Integer(), primary_key=True, index=True),
        sa.Column("steam_appid", sa.Integer(), nullable=False),
        sa.Column("game_name", sa.String(200), nullable=False),
        sa.Column("review_id", sa.String(50), nullable=False, unique=True),
        sa.Column("review_text", sa.Text(), nullable=False),
        sa.Column("voted_up", sa.Boolean(), default=True),
        sa.Column("votes_helpful", sa.Integer(), default=0),
        sa.Column("author_playtime_hours", sa.Float(), default=0.0),
        sa.Column("language", sa.String(20), default="english"),
        sa.Column("source", sa.String(20), default="library"),
        sa.Column("fetched_at", sa.DateTime(), nullable=True),
        sa.Column("training_input", sa.Text(), nullable=True),
        sa.Column("training_output", sa.Text(), nullable=True),
    )
    op.create_index("ix_game_reviews_steam_appid", "game_reviews", ["steam_appid"])
    op.create_index("ix_game_reviews_source", "game_reviews", ["source"])


def downgrade():
    op.drop_table("game_reviews")
