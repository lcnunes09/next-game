"""distinguish "HLTB has the game but no submitted times" from "no match"

Revision ID: 0040
Revises: 0039
Create Date: 2026-08-26

fetch_hltb_times() can return a confident title match where every duration
field is still empty — a real, if uncommon, state for a niche or
newly-listed game (confirmed live: "MUDANG: Two Hearts" matches HLTB's own
listing at 0.72 similarity, but every field is 0, since nobody has
submitted a completion time for it yet). Before this column existed,
hltb_main/extra/completionist all being null was the *only* signal
available, and it was ambiguous: it could mean that, or it could mean HLTB
has no match for this game at all. The UI told the user "still nothing on
HowLongToBeat" either way, which reads as "this game isn't on HLTB" even
when it demonstrably is.

Nullable and left unbackfilled, same reasoning as steam_appid_checked_at
(0039): existing rows' history of which of the two states applied is not
recoverable, and null just means "not yet distinguished" until the next
check restamps it either way.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0040"
down_revision: Union[str, None] = "0039"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "games",
        sa.Column("hltb_listed_no_data", sa.Boolean(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("games", "hltb_listed_no_data")
