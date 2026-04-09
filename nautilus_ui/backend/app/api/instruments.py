# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2025 Nautilus
# -------------------------------------------------------------------------------------------------

from typing import List

from fastapi import APIRouter
from fastapi import Depends
from fastapi import HTTPException
from fastapi import status
from pydantic import BaseModel
from pydantic import Field
from sqlalchemy import or_
from sqlalchemy import select

from app.api.auth import get_current_user
from app.database import async_session_maker
from app.models import Instrument
from app.models import User


router = APIRouter()


class InstrumentBase(BaseModel):
    """Base schema for instrument data."""

    symbol: str = Field(..., description="Trading symbol, e.g., 'BTC/USDT'")
    venue: str = Field(..., description="Exchange or venue name, e.g., 'BINANCE'")
    instrument_id: str = Field(
        ..., description="Full instrument identifier, e.g., 'BTC/USDT.BINANCE'"
    )
    asset_class: str = Field(..., description="Asset class: 'CRYPTO', 'FX', 'EQUITY', etc.")
    price_precision: int = Field(..., ge=0, description="Number of decimal places for price")
    size_precision: int = Field(..., ge=0, description="Number of decimal places for size/quantity")
    tick_size: str = Field(..., description="Minimum price movement as string, e.g., '0.01'")
    lot_size: str = Field(..., description="Minimum order size as string, e.g., '0.001'")


class InstrumentCreate(InstrumentBase):
    """Schema for creating a new instrument."""



class InstrumentResponse(InstrumentBase):
    """Schema for instrument response."""

    id: str
    user_id: str | None = None
    is_public: bool = False

    class Config:
        from_attributes = True


class InstrumentPreset(BaseModel):
    """Preset configuration for common instruments."""

    name: str
    symbol: str
    venue: str
    instrument_id: str
    asset_class: str
    price_precision: int
    size_precision: int
    tick_size: str
    lot_size: str


COMMON_INSTRUMENT_PRESETS: List[InstrumentPreset] = [
    InstrumentPreset(
        name="BTC/USDT (Binance)",
        symbol="BTC/USDT",
        venue="BINANCE",
        instrument_id="BTC/USDT.BINANCE",
        asset_class="CRYPTO",
        price_precision=2,
        size_precision=6,
        tick_size="0.01",
        lot_size="0.000001",
    ),
    InstrumentPreset(
        name="ETH/USDT (Binance)",
        symbol="ETH/USDT",
        venue="BINANCE",
        instrument_id="ETH/USDT.BINANCE",
        asset_class="CRYPTO",
        price_precision=2,
        size_precision=5,
        tick_size="0.01",
        lot_size="0.00001",
    ),
    InstrumentPreset(
        name="EUR/USD (FX)",
        symbol="EUR/USD",
        venue="SIM",
        instrument_id="EUR/USD.SIM",
        asset_class="FX",
        price_precision=5,
        size_precision=0,
        tick_size="0.00001",
        lot_size="1000",
    ),
    InstrumentPreset(
        name="AAPL (US Equity)",
        symbol="AAPL",
        venue="NYSE",
        instrument_id="AAPL.NYSE",
        asset_class="EQUITY",
        price_precision=2,
        size_precision=0,
        tick_size="0.01",
        lot_size="1",
    ),
]


@router.get("/presets", response_model=List[InstrumentPreset])
async def get_instrument_presets() -> List[InstrumentPreset]:
    """Get common instrument presets for easy creation."""
    return COMMON_INSTRUMENT_PRESETS


@router.get("/", response_model=List[InstrumentResponse])
async def list_instruments(current_user: User = Depends(get_current_user)) -> List[Instrument]:
    """List all instruments for the current user (includes public instruments)."""
    async with async_session_maker() as session:
        result = await session.execute(
            select(Instrument).where(
                or_(
                    Instrument.user_id == current_user.id,
                    Instrument.is_public.is_(True),
                )
            )
        )
        instruments = result.scalars().all()
        return list(instruments)


@router.post("/", response_model=InstrumentResponse, status_code=status.HTTP_201_CREATED)
async def create_instrument(
    instrument_data: InstrumentCreate, current_user: User = Depends(get_current_user)
) -> Instrument:
    """Create a new instrument definition."""
    async with async_session_maker() as session:
        # Check if instrument with same instrument_id already exists for this user
        result = await session.execute(
            select(Instrument).where(
                Instrument.user_id == current_user.id,
                Instrument.instrument_id == instrument_data.instrument_id,
            )
        )
        if result.scalar_one_or_none():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Instrument '{instrument_data.instrument_id}' already exists",
            )

        # Create new instrument
        instrument = Instrument(
            user_id=current_user.id,
            symbol=instrument_data.symbol,
            venue=instrument_data.venue,
            instrument_id=instrument_data.instrument_id,
            asset_class=instrument_data.asset_class,
            price_precision=instrument_data.price_precision,
            size_precision=instrument_data.size_precision,
            tick_size=instrument_data.tick_size,
            lot_size=instrument_data.lot_size,
        )
        session.add(instrument)
        await session.commit()
        await session.refresh(instrument)
        return instrument


@router.get("/{instrument_id}", response_model=InstrumentResponse)
async def get_instrument(
    instrument_id: str, current_user: User = Depends(get_current_user)
) -> Instrument:
    """Get a specific instrument by ID (includes public instruments)."""
    async with async_session_maker() as session:
        result = await session.execute(
            select(Instrument).where(
                Instrument.id == instrument_id,
                or_(
                    Instrument.user_id == current_user.id,
                    Instrument.is_public.is_(True),
                ),
            )
        )
        instrument = result.scalar_one_or_none()
        if instrument is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Instrument not found"
            )
        return instrument


@router.delete("/{instrument_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_instrument(
    instrument_id: str, current_user: User = Depends(get_current_user)
) -> None:
    """Delete an instrument."""
    async with async_session_maker() as session:
        result = await session.execute(
            select(Instrument).where(
                Instrument.id == instrument_id, Instrument.user_id == current_user.id
            )
        )
        instrument = result.scalar_one_or_none()
        if instrument is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Instrument not found"
            )
        await session.delete(instrument)
        await session.commit()
