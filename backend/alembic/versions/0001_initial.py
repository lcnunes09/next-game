"""initial schema

Revision ID: 0001
Revises: 
Create Date: 2026-03-09

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("steam_id", sa.String(20), nullable=False),
        sa.Column("display_name", sa.String(100), nullable=True),
        sa.Column("avatar_url", sa.String(500), nullable=True),
        sa.Column("profile_url", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("last_sync_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_users_id", "users", ["id"])
    op.create_index("ix_users_steam_id", "users", ["steam_id"], unique=True)

    op.create_table(
        "games",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("steam_appid", sa.Integer(), nullable=False),
        sa.Column("igdb_id", sa.Integer(), nullable=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("header_image", sa.String(500), nullable=True),
        sa.Column("capsule_image", sa.String(500), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("genres", postgresql.ARRAY(sa.String()), nullable=True),
        sa.Column("themes", postgresql.ARRAY(sa.String()), nullable=True),
        sa.Column("game_modes", postgresql.ARRAY(sa.String()), nullable=True),
        sa.Column("player_perspectives", postgresql.ARRAY(sa.String()), nullable=True),
        sa.Column("developer", sa.String(200), nullable=True),
        sa.Column("publisher", sa.String(200), nullable=True),
        sa.Column("release_year", sa.Integer(), nullable=True),
        sa.Column("igdb_rating", sa.Float(), nullable=True),
        sa.Column("igdb_rating_count", sa.Integer(), nullable=True),
        sa.Column("igdb_aggregated_rating", sa.Float(), nullable=True),
        sa.Column("hltb_main", sa.Float(), nullable=True),
        sa.Column("hltb_extra", sa.Float(), nullable=True),
        sa.Column("hltb_completionist", sa.Float(), nullable=True),
        sa.Column("igdb_enriched_at", sa.DateTime(), nullable=True),
        sa.Column("hltb_enriched_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_games_id", "games", ["id"])
    op.create_index("ix_games_steam_appid", "games", ["steam_appid"], unique=True)

    op.create_table(
        "user_games",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("game_id", sa.Integer(), nullable=False),
        sa.Column("playtime_minutes", sa.Integer(), nullable=True),
        sa.Column("playtime_2weeks", sa.Integer(), nullable=True),
        sa.Column("achievement_count", sa.Integer(), nullable=True),
        sa.Column("achievement_unlocked", sa.Integer(), nullable=True),
        sa.Column("achievement_score", sa.Float(), nullable=True),
        sa.Column("status", sa.String(20), nullable=True),
        sa.Column("personal_rating", sa.Integer(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("last_played", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["game_id"], ["games.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "game_id", name="uq_user_game"),
    )
    op.create_index("ix_user_games_id", "user_games", ["id"])
    op.create_index("ix_user_games_user_id", "user_games", ["user_id"])
    op.create_index("ix_user_games_game_id", "user_games", ["game_id"])

    op.create_table(
        "recommendations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("game_id", sa.Integer(), nullable=True),
        sa.Column("steam_appid", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(200), nullable=True),
        sa.Column("header_image", sa.String(500), nullable=True),
        sa.Column("score", sa.Float(), nullable=True),
        sa.Column("als_score", sa.Float(), nullable=True),
        sa.Column("content_score", sa.Float(), nullable=True),
        sa.Column("explanation_text", sa.Text(), nullable=True),
        sa.Column("generated_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["game_id"], ["games.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_recommendations_id", "recommendations", ["id"])
    op.create_index("ix_recommendations_user_id", "recommendations", ["user_id"])
    op.create_index("ix_recommendations_steam_appid", "recommendations", ["steam_appid"])


def downgrade() -> None:
    op.drop_table("recommendations")
    op.drop_table("user_games")
    op.drop_table("games")
    op.drop_table("users")
