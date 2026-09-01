"""track a game's IGDB dlcs/expansions, for a "has DLC" hedge

Revision ID: 0057
Revises: 0056
Create Date: 2026-09-01

Grounded continue-playing nudges, PR2: a game sitting at high-but-not-100%
achievement completion might genuinely be waiting on DLC to unlock the rest
— but nothing in this schema could ever say so, since IGDB's own `dlcs`/
`expansions` fields (distinct from `version_parent`, which tracks alternate
editions of the same release, not add-on content) were never queried.

Scope is deliberately narrow: this only answers "does this game have DLC
at all", never "does the user own it" (a separate, per-platform ownership
question, still unanswered — see the plan's own Deferred section) or "is
a specific locked achievement gated by that DLC" (no platform API used in
this codebase exposes that link for Steam/Xbox at all). Nullable, no
backfill — same precedent as 0046_game_igdb_version_parent.py: new/
re-enriched games pick it up going forward.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0057"
down_revision: Union[str, None] = "0056"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "games",
        sa.Column("igdb_dlc_ids", sa.ARRAY(sa.Integer()), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("games", "igdb_dlc_ids")
