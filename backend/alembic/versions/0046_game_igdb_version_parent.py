"""track a game's IGDB version_parent, to recognize sibling editions

Revision ID: 0046
Revises: 0045
Create Date: 2026-08-29

Different editions of the same release ("NieR:Automata" vs its "Become as
Gods Edition") are necessarily separate rows here — different Steam app ids,
often different igdb_ids too — and nothing linked them, so discover could
recommend an edition of a game the user already owns under a different one.
IGDB's own `version_parent` field is the precise, non-fuzzy signal for this
(distinct from a sequel relationship, which this must never be confused
with). Nullable, no backfill here — see the follow-up backfill script for
already-enriched games; new/re-enriched games pick it up going forward.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0046"
down_revision: Union[str, None] = "0045"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "games",
        sa.Column("igdb_version_parent", sa.Integer(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("games", "igdb_version_parent")
