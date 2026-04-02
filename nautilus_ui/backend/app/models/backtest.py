# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2025 Nautilus
# -------------------------------------------------------------------------------------------------

from datetime import datetime
from typing import Optional
from uuid import uuid4

from sqlalchemy import DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class BacktestRun(Base):
    """Backtest execution run."""

    __tablename__ = "backtest_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    strategy_id: Mapped[str] = mapped_column(ForeignKey("strategies.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)  # pending, running, done, error
    progress: Mapped[float] = mapped_column(default=0.0, nullable=False)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    result_file_path: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    # Performance metrics (populated on completion)
    total_return: Mapped[Optional[float]] = mapped_column(nullable=True)
    sharpe_ratio: Mapped[Optional[float]] = mapped_column(nullable=True)
    max_drawdown: Mapped[Optional[float]] = mapped_column(nullable=True)
    win_rate: Mapped[Optional[float]] = mapped_column(nullable=True)
    total_trades: Mapped[Optional[int]] = mapped_column(nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
