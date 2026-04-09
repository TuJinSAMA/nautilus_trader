# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2025 Nautilus
# -------------------------------------------------------------------------------------------------

"""Shared dataset model for public data."""

from datetime import datetime
from uuid import uuid4

from sqlalchemy import DateTime
from sqlalchemy import String
from sqlalchemy.orm import Mapped
from sqlalchemy.orm import mapped_column

from app.database import Base


class SharedDataset(Base):
    """Shared/Public dataset metadata."""

    __tablename__ = "shared_datasets"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(String(500), nullable=True)

    # Instrument info
    instrument_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    symbol: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    venue: Mapped[str] = mapped_column(String(50), nullable=False)

    # Data type info
    data_type: Mapped[str] = mapped_column(
        String(50), nullable=False
    )  # 'bar', 'quote_tick', 'trade_tick'
    bar_spec: Mapped[str] = mapped_column(
        String(50), nullable=True
    )  # e.g., '1-HOUR-LAST' (for bar type only)

    # File paths
    catalog_path: Mapped[str] = mapped_column(
        String(500), nullable=False
    )  # Path to data directory: data/shared/{venue}/{symbol}
    file_pattern: Mapped[str] = mapped_column(
        String(100), nullable=False, default="*.parquet"
    )  # File match pattern

    # Metadata
    start_date: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    end_date: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    row_count: Mapped[int | None] = mapped_column(nullable=True)
    file_count: Mapped[int] = mapped_column(nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
