"""Update shared_datasets schema

Revision ID: update_shared_datasets_schema
Revises: add_shared_data_support
Create Date: 2026-04-07 20:20:00.000000

"""

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "update_shared_datasets_schema"
down_revision = "add_shared_data_support"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add new columns
    op.add_column("shared_datasets", sa.Column("symbol", sa.String(50), nullable=True))
    op.add_column("shared_datasets", sa.Column("catalog_path", sa.String(500), nullable=True))
    op.add_column(
        "shared_datasets",
        sa.Column("file_pattern", sa.String(100), nullable=True, server_default="*.parquet"),
    )
    op.add_column(
        "shared_datasets", sa.Column("file_count", sa.Integer(), nullable=False, server_default="0")
    )

    # Create index on symbol
    op.create_index("ix_shared_datasets_symbol", "shared_datasets", ["symbol"])

    # Migrate existing data
    op.execute("""
        UPDATE shared_datasets 
        SET 
            symbol = 'IF',
            catalog_path = 'data/shared/CFFEX/IF',
            file_pattern = '*.parquet',
            file_count = 0
        WHERE instrument_id = 'IF.CFFEX'
    """)

    # Make columns NOT NULL after migration
    op.alter_column("shared_datasets", "symbol", nullable=False)
    op.alter_column("shared_datasets", "catalog_path", nullable=False)
    op.alter_column("shared_datasets", "file_pattern", nullable=False)

    # Drop old file_path column
    op.drop_column("shared_datasets", "file_path")


def downgrade() -> None:
    # Add file_path column back
    op.add_column("shared_datasets", sa.Column("file_path", sa.String(500), nullable=True))

    # Migrate data back
    op.execute("""
        UPDATE shared_datasets 
        SET file_path = catalog_path
    """)

    # Make file_path NOT NULL
    op.alter_column("shared_datasets", "file_path", nullable=False)

    # Drop new columns
    op.drop_column("shared_datasets", "file_count")
    op.drop_column("shared_datasets", "file_pattern")
    op.drop_column("shared_datasets", "catalog_path")
    op.drop_column("shared_datasets", "symbol")

    # Drop index
    op.drop_index("ix_shared_datasets_symbol", "shared_datasets")
