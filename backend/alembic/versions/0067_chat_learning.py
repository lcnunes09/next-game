"""keep AI chat turns and feedback on this machine

Revision ID: 0067
Revises: 0066
Create Date: 2026-12-23

chat_turns / chat_feedback hold the player's own chat questions and answers so
chat quality can be measured locally (specs/chat-visible-grounding.md, L1).
users.chat_learning is the on/off switch, on by default. Nothing here leaves
the machine; the tables are in the whole-database backups like every other.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0067"
down_revision: Union[str, None] = "0066"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("chat_learning", sa.Boolean(), nullable=False, server_default=sa.text("true")))
    op.create_table(
        "chat_turns",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("thread_id", sa.String(64), nullable=True),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("answer", sa.Text(), nullable=False),
        sa.Column("source", sa.String(20), nullable=False, server_default="model"),
        sa.Column("dropped_sentences", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("selectors", sa.String(300), nullable=False, server_default=""),
        sa.Column("model_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_chat_turns_id", "chat_turns", ["id"])
    op.create_index("ix_chat_turns_user_id", "chat_turns", ["user_id"])
    op.create_index("ix_chat_turns_thread_id", "chat_turns", ["thread_id"])
    op.create_index("ix_chat_turns_created_at", "chat_turns", ["created_at"])
    op.create_table(
        "chat_feedback",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("turn_id", sa.Integer(), sa.ForeignKey("chat_turns.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("rating", sa.Integer(), nullable=True),
        sa.Column("correction", sa.Text(), nullable=True),
        sa.Column("correction_game_id", sa.Integer(), sa.ForeignKey("games.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_chat_feedback_id", "chat_feedback", ["id"])
    op.create_index("ix_chat_feedback_turn_id", "chat_feedback", ["turn_id"])
    op.create_index("ix_chat_feedback_user_id", "chat_feedback", ["user_id"])


def downgrade() -> None:
    op.drop_table("chat_feedback")
    op.drop_table("chat_turns")
    op.drop_column("users", "chat_learning")
