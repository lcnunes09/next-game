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


# The messages that asked for a new sign-in when this migration was written, kept here as they were
# so a later rewording elsewhere cannot change what the backfill does.
SIGN_IN_FAILED_MESSAGES = (
    "That PlayStation code didn't work — it may be malformed, already used, or expired. Get a fresh one and try again.",
    'That PlayStation session has expired — link your account again on the Platforms tab.',
    'The PlayStation authorisation is missing. Link the account again.',
    'The Xbox authorisation is no longer valid. Link the account again.',
    'The Xbox authorisation is no longer valid. Select Reconnect to link the account again.',
    "The saved sign-in for this account can't be read because the encryption key changed. Link the account again.",
    'This Nintendo Switch link has stopped working — link it again from Settings.',
    'This Nintendo link has expired or was already used. Start the link again.',
    "Your PlayStation code has stopped working — most likely it's simply expired, which happens roughly every 10 days. Paste a fresh one to keep syncing.",
)


def upgrade() -> None:
    op.add_column("platform_accounts", sa.Column("sync_outcome", sa.String(16), nullable=True))
    accounts = sa.table("platform_accounts", sa.column("sync_last_error", sa.Text), sa.column("sync_outcome", sa.String))
    op.execute(
        accounts.update()
        .where(accounts.c.sync_last_error.in_(list(SIGN_IN_FAILED_MESSAGES)))
        .values(sync_outcome="sign_in_failed")
    )
    op.execute(
        accounts.update()
        .where(accounts.c.sync_last_error.is_not(None), accounts.c.sync_outcome.is_(None))
        .values(sync_outcome="error")
    )


def downgrade() -> None:
    op.drop_column("platform_accounts", "sync_outcome")
