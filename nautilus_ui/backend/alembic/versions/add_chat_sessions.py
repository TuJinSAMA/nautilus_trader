"""Add chat_sessions table and session_id to chat_messages

Revision ID: add_chat_sessions
Revises: bb458fb64336
Create Date: 2026-04-07

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "add_chat_sessions"
down_revision: Union[str, None] = "bb458fb64336"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Create chat_sessions table
    op.create_table(
        "chat_sessions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False, server_default="New Chat"),
        sa.Column("is_deleted", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_chat_sessions_user_id"), "chat_sessions", ["user_id"], unique=False)

    # Add session_id to chat_messages (nullable first)
    op.add_column("chat_messages", sa.Column("session_id", sa.String(length=36), nullable=True))
    op.create_index(
        op.f("ix_chat_messages_session_id"), "chat_messages", ["session_id"], unique=False
    )

    # Migrate existing data: create a new session for each user's existing messages
    # Use the user_id as the session_id (they're both UUIDs)
    op.execute("""
        INSERT INTO chat_sessions (id, user_id, title, is_deleted, created_at, updated_at)
        SELECT 
            u.id,
            u.id,
            'Previous Chat',
            false,
            COALESCE((SELECT MIN(created_at) FROM chat_messages WHERE user_id = u.id), NOW()),
            COALESCE((SELECT MAX(created_at) FROM chat_messages WHERE user_id = u.id), NOW())
        FROM users u
        WHERE EXISTS (SELECT 1 FROM chat_messages WHERE user_id = u.id)
    """)

    # Assign existing messages to the new sessions
    op.execute("""
        UPDATE chat_messages
        SET session_id = user_id
        WHERE session_id IS NULL
    """)

    # Make session_id non-nullable
    op.alter_column("chat_messages", "session_id", nullable=False)

    # Add foreign key constraint
    op.create_foreign_key(
        op.f("fk_chat_messages_session_id"),
        "chat_messages",
        "chat_sessions",
        ["session_id"],
        ["id"],
    )


def downgrade() -> None:
    # Remove foreign key constraint
    op.drop_constraint(op.f("fk_chat_messages_session_id"), "chat_messages", type_="foreignkey")

    # Make session_id nullable
    op.alter_column("chat_messages", "session_id", nullable=True)

    # Drop session_id column
    op.drop_index(op.f("ix_chat_messages_session_id"), table_name="chat_messages")
    op.drop_column("chat_messages", "session_id")

    # Drop chat_sessions table
    op.drop_index(op.f("ix_chat_sessions_user_id"), table_name="chat_sessions")
    op.drop_table("chat_sessions")
