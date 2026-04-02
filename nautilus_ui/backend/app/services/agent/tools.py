# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2025 Nautilus
# -------------------------------------------------------------------------------------------------

"""Agent tool definitions for LangGraph integration."""

from typing import Optional

from langchain_core.tools import tool
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import async_session_maker
from app.models import Instrument


class InstrumentInput(BaseModel):
    """Input schema for create_instrument tool."""

    symbol: str = Field(..., description="Trading symbol, e.g., 'BTC/USDT'")
    venue: str = Field(..., description="Exchange or venue name, e.g., 'BINANCE'")
    asset_class: str = Field(..., description="Asset class: 'CRYPTO', 'FX', 'EQUITY', etc.")
    price_precision: int = Field(..., ge=0, description="Number of decimal places for price")
    size_precision: int = Field(..., ge=0, description="Number of decimal places for size/quantity")
    tick_size: str = Field(..., description="Minimum price movement as string, e.g., '0.01'")
    lot_size: str = Field(..., description="Minimum order size as string, e.g., '0.001'")


@tool
async def create_instrument(
    user_id: str,
    symbol: str,
    venue: str,
    asset_class: str,
    price_precision: int,
    size_precision: int,
    tick_size: str,
    lot_size: str,
) -> str:
    """Create an instrument definition for backtesting.

    Required before uploading data. Defines the trading instrument's specifications
    including price/size precision, tick size, and lot size.

    Args:
        user_id: The user ID creating the instrument
        symbol: Trading symbol (e.g., 'BTC/USDT')
        venue: Exchange or venue name (e.g., 'BINANCE')
        asset_class: Asset class ('CRYPTO', 'FX', 'EQUITY')
        price_precision: Number of decimal places for price
        size_precision: Number of decimal places for size/quantity
        tick_size: Minimum price movement as string
        lot_size: Minimum order size as string

    Returns:
        Success message with instrument ID or error message

    Example:
        create_instrument(
            user_id="user-123",
            symbol="BTC/USDT",
            venue="BINANCE",
            asset_class="CRYPTO",
            price_precision=2,
            size_precision=6,
            tick_size="0.01",
            lot_size="0.000001"
        )
    """
    try:
        # Construct instrument_id (format: SYMBOL.VENUE)
        instrument_id = f"{symbol}.{venue}"

        async with async_session_maker() as session:
            # Check if instrument already exists for this user
            result = await session.execute(
                select(Instrument).where(
                    Instrument.user_id == user_id,
                    Instrument.instrument_id == instrument_id,
                )
            )
            existing = result.scalar_one_or_none()

            if existing:
                return f"Instrument '{instrument_id}' already exists for this user with ID: {existing.id}"

            # Create new instrument
            instrument = Instrument(
                user_id=user_id,
                symbol=symbol,
                venue=venue,
                instrument_id=instrument_id,
                asset_class=asset_class,
                price_precision=price_precision,
                size_precision=size_precision,
                tick_size=tick_size,
                lot_size=lot_size,
            )
            session.add(instrument)
            await session.commit()
            await session.refresh(instrument)

            return f"Successfully created instrument '{instrument_id}' with ID: {instrument.id}"

    except Exception as e:
        return f"Error creating instrument: {str(e)}"


@tool
async def get_instrument(user_id: str, instrument_id: str) -> str:
    """Get an instrument definition by ID.

    Args:
        user_id: The user ID
        instrument_id: The instrument ID (format: SYMBOL.VENUE, e.g., 'BTC/USDT.BINANCE')

    Returns:
        Instrument details or error message
    """
    try:
        async with async_session_maker() as session:
            result = await session.execute(
                select(Instrument).where(
                    Instrument.user_id == user_id,
                    Instrument.instrument_id == instrument_id,
                )
            )
            instrument = result.scalar_one_or_none()

            if not instrument:
                return f"Instrument '{instrument_id}' not found for this user"

            return (
                f"Instrument '{instrument_id}':\n"
                f"  Asset Class: {instrument.asset_class}\n"
                f"  Price Precision: {instrument.price_precision}\n"
                f"  Size Precision: {instrument.size_precision}\n"
                f"  Tick Size: {instrument.tick_size}\n"
                f"  Lot Size: {instrument.lot_size}\n"
                f"  Created: {instrument.created_at}"
            )

    except Exception as e:
        return f"Error retrieving instrument: {str(e)}"


@tool
async def list_instruments(user_id: str) -> str:
    """List all instruments for a user.

    Args:
        user_id: The user ID

    Returns:
        List of instruments or message if none found
    """
    try:
        async with async_session_maker() as session:
            result = await session.execute(select(Instrument).where(Instrument.user_id == user_id))
            instruments = result.scalars().all()

            if not instruments:
                return "No instruments found for this user"

            instrument_list = []
            for inst in instruments:
                instrument_list.append(
                    f"  - {inst.instrument_id} ({inst.asset_class}): "
                    f"price_prec={inst.price_precision}, size_prec={inst.size_precision}"
                )

            return "Instruments:\n" + "\n".join(instrument_list)

    except Exception as e:
        return f"Error listing instruments: {str(e)}"


# All available tools for the agent
AGENT_TOOLS = [create_instrument, get_instrument, list_instruments]
