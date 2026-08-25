"""track when a user_game's status was last explicitly set

Revision ID: 0038
Revises: 0037
Create Date: 2026-08-25

Folding two library rows for the same game (game_merge.merge) has to decide
whose locked status wins when BOTH sides were manually set — e.g. a game
paused on one platform's entry while another platform's entry for the same
title is already locked to something else. Without any notion of which one
is more recent, the merge silently kept the survivor's status and discarded
the loser's, which could drop a status the user had just set. This column
lets the merge pick whichever side was actually set more recently instead of
guessing.

Nullable and left unbackfilled: existing locked rows have no reliable "when"
to backfill from, and a null value falls back to the existing pick during
a merge rather than winning a tie it has no real claim to.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0038"
down_revision: Union[str, None] = "0037"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "user_games",
        sa.Column("status_updated_at", sa.DateTime(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("user_games", "status_updated_at")
