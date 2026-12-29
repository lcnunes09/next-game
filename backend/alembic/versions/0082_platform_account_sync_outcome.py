"""add platform_accounts.sync_outcome, the stored result of the last sync

Revision ID: 0082
Revises: 0081
Create Date: 2026-12-29

Which stops mean "sign in again" used to be decided by comparing the stored
message text with a list. The result is now stored beside the message
(specs/platform-call-safety.md, Phase 2b): ok, partial, throttled, paused,
sign_in_failed or error. Existing rows get the outcome their message meant:
sign_in_failed for the messages that asked for a new sign-in, error for any other
message. Additive only; the downgrade drops just this column.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0082"
down_revision: Union[str, None] = "0081"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    from services import sync_messages

    op.add_column("platform_accounts", sa.Column("sync_outcome", sa.String(16), nullable=True))
    accounts = sa.table("platform_accounts", sa.column("sync_last_error", sa.Text), sa.column("sync_outcome", sa.String))
    op.execute(
        accounts.update()
        .where(accounts.c.sync_last_error.in_(sorted(sync_messages.LEGACY_SIGN_IN_MESSAGES)))
        .values(sync_outcome="sign_in_failed")
    )
    op.execute(
        accounts.update()
        .where(accounts.c.sync_last_error.is_not(None), accounts.c.sync_outcome.is_(None))
        .values(sync_outcome="error")
    )


def downgrade() -> None:
    op.drop_column("platform_accounts", "sync_outcome")
