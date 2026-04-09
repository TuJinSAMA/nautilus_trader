"""Remove user_id from chat_messages

Revision ID: remove_user_id_msg
Revises: add_chat_sessions
Create Date: 2026-04-07

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "remove_user_id_msg"
down_revision: Union[str, None] = "add_chat_sessions"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint(
        "chat_messages_user_id_fkey",
        "chat_messages",
        type_="foreignkey",
    )
    op.drop_column("chat_messages", "user_id")


def downgrade() -> None:
    op.add_column(
        "chat_messages",
        sa.Column("user_id", sa.String(length=36), nullable=False),
    )
    op.create_foreign_key(
        "chat_messages_user_id_fkey",
        "chat_messages",
        "users",
        ["user_id"],
        ["id"],
    )
