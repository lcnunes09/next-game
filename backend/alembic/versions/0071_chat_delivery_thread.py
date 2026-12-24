"""link chat pick records to their chat thread

Revision ID: 0071
Revises: 0070
Create Date: 2026-12-24

recommendation_delivered.chat_thread_id lets deleting one chat thread remove
the pick records that thread made (specs/grounded-chat-picks.md). The column
is nullable and existing rows are not touched: records made before this
migration stay as unlinked rows, removed only by "chat-data delete".
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0071"
down_revision: Union[str, None] = "0070"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("recommendation_delivered", sa.Column("chat_thread_id", sa.String(64), nullable=True))
    op.create_index("ix_recommendation_delivered_chat_thread_id", "recommendation_delivered", ["chat_thread_id"])


def downgrade() -> None:
    op.drop_index("ix_recommendation_delivered_chat_thread_id", table_name="recommendation_delivered")
    op.drop_column("recommendation_delivered", "chat_thread_id")
