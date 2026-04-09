"""Add is_public to instruments and shared_datasets table

Revision ID: add_shared_data_support
Revises: add_chat_sessions
Create Date: 2026-04-07 19:30:00.000000

"""

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "add_shared_data_support"
down_revision = "remove_user_id_msg"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add is_public column to instruments table
    op.add_column(
        "instruments", sa.Column("is_public", sa.Boolean(), nullable=False, server_default="false")
    )

    # Create index on is_public for faster queries
    op.create_index("ix_instruments_is_public", "instruments", ["is_public"])

    # Allow user_id to be NULL for public instruments
    op.alter_column("instruments", "user_id", existing_type=sa.String(36), nullable=True)

    # Create shared_datasets table
    op.create_table(
        "shared_datasets",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.String(500), nullable=True),
        sa.Column("instrument_id", sa.String(100), nullable=False),
        sa.Column("venue", sa.String(50), nullable=False),
        sa.Column("data_type", sa.String(50), nullable=False),
        sa.Column("bar_spec", sa.String(50), nullable=True),
        sa.Column("file_path", sa.String(500), nullable=False),
        sa.Column("start_date", sa.DateTime(), nullable=True),
        sa.Column("end_date", sa.DateTime(), nullable=True),
        sa.Column("row_count", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )

    # Create indices for shared_datasets
    op.create_index("ix_shared_datasets_instrument_id", "shared_datasets", ["instrument_id"])


def downgrade() -> None:
    # Drop shared_datasets table
    op.drop_index("ix_shared_datasets_instrument_id", "shared_datasets")
    op.drop_table("shared_datasets")

    # Revert user_id to NOT NULL
    op.alter_column("instruments", "user_id", existing_type=sa.String(36), nullable=False)

    # Drop is_public column and index
    op.drop_index("ix_instruments_is_public", "instruments")
    op.drop_column("instruments", "is_public")
