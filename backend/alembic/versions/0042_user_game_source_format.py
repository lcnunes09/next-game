"""track digital vs physical ownership, independent of platform

Revision ID: 0042
Revises: 0041
Create Date: 2026-08-27

A game's platform (Steam, Xbox, PS4, PS5, ...) and its format (digital,
physical) are independent facts. The same title can be owned on one console
physically and another digitally — a PS4 disc alongside a PS5 digital
purchase — or even the same console both ways. No sync provider can report
this on its own: Steam and Xbox libraries are always digital, and PSN's API
has no purchase-format field at all, so every synced row starts as "digital"
and stays user-correctable from there (the actual correction UI is a
follow-up change, not part of this migration).

Backfilled to 'digital' for every existing row: that is accurate for 100% of
today's Steam/Xbox data and the great majority of PlayStation data (per a
direct account check) — the exceptions get corrected individually once the
correction UI ships, not guessed at here.

The unique constraint widens from (user_game_id, platform) to
(user_game_id, platform, format), so a physical and a digital copy on the
same platform can coexist as two distinct rows rather than colliding.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0042"
down_revision: Union[str, None] = "0041"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "user_game_sources",
        sa.Column("format", sa.String(length=10), nullable=False, server_default="digital"),
    )
    op.drop_constraint("uq_user_game_source_platform", "user_game_sources", type_="unique")
    op.create_unique_constraint(
        "uq_user_game_source_platform_format",
        "user_game_sources",
        ["user_game_id", "platform", "format"],
    )


def downgrade() -> None:
    op.drop_constraint("uq_user_game_source_platform_format", "user_game_sources", type_="unique")
    op.create_unique_constraint(
        "uq_user_game_source_platform",
        "user_game_sources",
        ["user_game_id", "platform"],
    )
    op.drop_column("user_game_sources", "format")
