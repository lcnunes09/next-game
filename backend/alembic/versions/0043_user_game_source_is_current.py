"""let a user mark which source they're actually playing

Revision ID: 0043
Revises: 0042
Create Date: 2026-08-27

"Playing here" was auto-derived from whichever source has the most recent
last_played — a real signal, but only when a source actually has one. A
manually recorded copy (see add_source) never has last_played at all, since
nothing synced it, so a physical-only game had no way to be marked as the
one being played. is_current makes that an explicit, user-set fact instead
of something only inferable from sync data: at most one source per
UserGame should carry it, enforced in code (see api/library.py's
set_source_current), not a constraint here — SQLite/Postgres partial unique
indexes diverge enough in this codebase's dev-vs-prod split that the
simpler rule is "the endpoint always clears every sibling before setting
this one."
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0043"
down_revision: Union[str, None] = "0042"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "user_game_sources",
        sa.Column("is_current", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("user_game_sources", "is_current")
