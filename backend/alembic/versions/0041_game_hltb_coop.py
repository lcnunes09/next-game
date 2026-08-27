"""add a co-op/multiplayer completion time, separate from single-player

Revision ID: 0041
Revises: 0040
Create Date: 2026-08-27

fetch_hltb_times only ever read main_story/main_extra/completionist — the
single-player-style categories howlongtobeatpy exposes. For a "multi"-type
game (an MMO, a co-op-focused title), HLTB tracks completion time under
coop_time/mp_time instead, and those fields were never looked at, so a real
number sat right there while the app reported nothing.

Confirmed live: "Project: Gorgon" (an MMORPG) has main_story/main_extra/
completionist all 0.0 on HLTB, but a real 56.13h under "Co-Op" — the exact
thing a user pointed at, quoting HLTB's own page, to report this.

Nullable and left unbackfilled, same reasoning as hltb_listed_no_data
(0040): existing rows simply never had this field checked, and null means
"not yet checked for this," the same as any newly-ingested row.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0041"
down_revision: Union[str, None] = "0040"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "games",
        sa.Column("hltb_coop", sa.Float(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("games", "hltb_coop")
