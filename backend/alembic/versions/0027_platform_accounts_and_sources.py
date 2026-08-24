"""multi-platform: platform accounts, game refs, per-platform sources

Revision ID: 0027
Revises: 0026
Create Date: 2026-08-23

Generalises the Steam-only identifiers so a second (and third) platform can be
added without further schema changes:

- platform_accounts   one linked account per user per platform, with its own
                      sync state — one platform failing must not mark the
                      others stale, which users.library_sync_* could not express.
- game_platform_refs  a game's id on each platform. A child table rather than
                      games.xbox_title_id / games.psn_title_id, so identifying a
                      game on a new service costs a row, not a migration.
- user_game_sources   what each platform knows about one of the user's games.
                      UserGame stays the single library entry; this is the
                      evidence behind it.

Nothing is removed and nothing changes behaviour: users.steam_id,
games.steam_appid and the users.library_sync_* columns all remain, and remain
the columns the app reads. This migration only populates the new shape from
them so later phases can switch over.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0027"
down_revision: Union[str, None] = "0026"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

STEAM = "steam"


def upgrade() -> None:
    op.create_table(
        "platform_accounts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("platform", sa.String(20), nullable=False),
        sa.Column("platform_user_id", sa.String(64), nullable=False),
        sa.Column("display_name", sa.String(100), nullable=True),
        sa.Column("avatar_url", sa.String(500), nullable=True),
        sa.Column("profile_url", sa.String(500), nullable=True),
        sa.Column("linked_at", sa.DateTime(), nullable=True),
        sa.Column("last_sync_at", sa.DateTime(), nullable=True),
        sa.Column("sync_started_at", sa.DateTime(), nullable=True),
        sa.Column("sync_last_error", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "platform", name="uq_platform_account_user_platform"),
        sa.UniqueConstraint("platform", "platform_user_id", name="uq_platform_account_identity"),
    )
    op.create_index("ix_platform_accounts_id", "platform_accounts", ["id"])
    op.create_index("ix_platform_accounts_user_id", "platform_accounts", ["user_id"])

    op.create_table(
        "game_platform_refs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("game_id", sa.Integer(), nullable=False),
        sa.Column("platform", sa.String(20), nullable=False),
        sa.Column("platform_game_id", sa.String(64), nullable=False),
        sa.ForeignKeyConstraint(["game_id"], ["games.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("platform", "platform_game_id", name="uq_game_platform_ref_identity"),
    )
    op.create_index("ix_game_platform_refs_id", "game_platform_refs", ["id"])
    op.create_index("ix_game_platform_refs_game_id", "game_platform_refs", ["game_id"])

    op.create_table(
        "user_game_sources",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_game_id", sa.Integer(), nullable=False),
        sa.Column("platform", sa.String(20), nullable=False),
        sa.Column("platform_game_id", sa.String(64), nullable=True),
        # Nullable on purpose: null means "played, duration unknown". Some Xbox
        # titles report no playtime at all, and 0 would be a false claim.
        sa.Column("playtime_minutes", sa.Integer(), nullable=True),
        sa.Column("last_played", sa.DateTime(), nullable=True),
        sa.Column("achievements_unlocked", sa.Integer(), nullable=True),
        sa.Column("achievements_total", sa.Integer(), nullable=True),
        sa.Column("completion_pct", sa.Float(), nullable=True),
        sa.Column("points_earned", sa.Integer(), nullable=True),
        sa.Column("points_total", sa.Integer(), nullable=True),
        sa.Column("platform_extra", sa.JSON(), nullable=True),
        sa.Column("synced_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["user_game_id"], ["user_games.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_game_id", "platform", name="uq_user_game_source_platform"),
    )
    op.create_index("ix_user_game_sources_id", "user_game_sources", ["id"])
    op.create_index("ix_user_game_sources_user_game_id", "user_game_sources", ["user_game_id"])

    _backfill_steam()


def _backfill_steam() -> None:
    """Populate the new tables from the existing Steam-shaped columns."""
    conn = op.get_bind()

    conn.execute(
        sa.text(
            """
            INSERT INTO platform_accounts (
                user_id, platform, platform_user_id, display_name, avatar_url,
                profile_url, linked_at, last_sync_at, sync_started_at, sync_last_error
            )
            SELECT id, :platform, steam_id, display_name, avatar_url,
                   profile_url, created_at, last_sync_at, library_sync_started_at,
                   library_sync_last_error
            FROM users
            WHERE steam_id IS NOT NULL
            """
        ),
        {"platform": STEAM},
    )

    conn.execute(
        sa.text(
            """
            INSERT INTO game_platform_refs (game_id, platform, platform_game_id)
            SELECT id, :platform, CAST(steam_appid AS VARCHAR)
            FROM games
            WHERE steam_appid IS NOT NULL
            """
        ),
        {"platform": STEAM},
    )

    # Steam reports playtime for every owned game, so 0 here genuinely means
    # "never launched" — unlike Xbox, where absent and zero are different things.
    conn.execute(
        sa.text(
            """
            INSERT INTO user_game_sources (
                user_game_id, platform, platform_game_id, playtime_minutes,
                last_played, achievements_unlocked, achievements_total,
                completion_pct, synced_at
            )
            SELECT ug.id, :platform, CAST(g.steam_appid AS VARCHAR), ug.playtime_minutes,
                   ug.last_played, ug.achievement_unlocked, ug.achievement_count,
                   ug.achievement_score, u.last_sync_at
            FROM user_games ug
            JOIN games g ON g.id = ug.game_id
            JOIN users u ON u.id = ug.user_id
            WHERE g.steam_appid IS NOT NULL
            """
        ),
        {"platform": STEAM},
    )


def downgrade() -> None:
    op.drop_index("ix_user_game_sources_user_game_id", table_name="user_game_sources")
    op.drop_index("ix_user_game_sources_id", table_name="user_game_sources")
    op.drop_table("user_game_sources")

    op.drop_index("ix_game_platform_refs_game_id", table_name="game_platform_refs")
    op.drop_index("ix_game_platform_refs_id", table_name="game_platform_refs")
    op.drop_table("game_platform_refs")

    op.drop_index("ix_platform_accounts_user_id", table_name="platform_accounts")
    op.drop_index("ix_platform_accounts_id", table_name="platform_accounts")
    op.drop_table("platform_accounts")
