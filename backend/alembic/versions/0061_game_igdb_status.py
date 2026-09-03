"""add igdb_status to games

Revision ID: 0061
Revises: 0060
Create Date: 2026-09-03

Confirmed live: "Ghost of Yotei: Complete Edition" showed up in New
Releases labeled "Released 22 days ago" despite not actually being out
yet — relying on first_release_date alone let a wrong/early IGDB date
mislabel an unreleased game as released. This column stores IGDB's own
release-status enum (0=released, 2=alpha, 3=beta, 4=early_access,
5=offline, 6=cancelled, 7=rumored, 8=delisted) so the New Releases
candidate query can cross-check the date against it. Not backfilled
onto the ~10k existing rows — NULL means "never checked," treated
permissively.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0061"
down_revision: Union[str, None] = "0060"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("games", sa.Column("igdb_status", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("games", "igdb_status")
