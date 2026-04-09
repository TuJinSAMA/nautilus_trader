# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2025 Nautilus
# -------------------------------------------------------------------------------------------------

from datetime import datetime
from uuid import uuid4

from sqlalchemy import Boolean
from sqlalchemy import DateTime
from sqlalchemy import ForeignKey
from sqlalchemy import String
from sqlalchemy.orm import Mapped
from sqlalchemy.orm import mapped_column

from app.database import Base


class Instrument(Base):
    """Instrument definition for backtesting."""

    __tablename__ = "instruments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=True)
    symbol: Mapped[str] = mapped_column(String(50), nullable=False)
    venue: Mapped[str] = mapped_column(String(50), nullable=False)
    instrument_id: Mapped[str] = mapped_column(
        String(100), nullable=False
    )  # e.g., "BTC/USDT.BINANCE"
    asset_class: Mapped[str] = mapped_column(String(20), nullable=False)  # CRYPTO, FX, EQUITY
    price_precision: Mapped[int] = mapped_column(nullable=False)
    size_precision: Mapped[int] = mapped_column(nullable=False)
    tick_size: Mapped[str] = mapped_column(String(20), nullable=False)
    lot_size: Mapped[str] = mapped_column(String(20), nullable=False)
    is_public: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
