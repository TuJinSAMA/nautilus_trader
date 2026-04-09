# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2025 Nautilus
# -------------------------------------------------------------------------------------------------

"""Public shared data API endpoints."""

from pathlib import Path
from typing import List

from fastapi import APIRouter
from fastapi import Depends
from fastapi import HTTPException
from fastapi import status
from pydantic import BaseModel
from sqlalchemy import select

from app.api.auth import get_current_user_optional
from app.config import settings
from app.database import async_session_maker
from app.models import Instrument
from app.models import SharedDataset
from app.models import User


router = APIRouter()

# Shared data directory
SHARED_DATA_DIR = Path(settings.shared_data_dir)


class SharedDatasetResponse(BaseModel):
    """Shared dataset metadata response."""

    id: str
    name: str
    description: str | None
    instrument_id: str
    venue: str
    data_type: str
    bar_spec: str | None
    start_date: str | None
    end_date: str | None
    row_count: int | None

    class Config:
        from_attributes = True


class PublicInstrumentResponse(BaseModel):
    """Public instrument response."""

    id: str
    symbol: str
    venue: str
    instrument_id: str
    asset_class: str
    price_precision: int
    size_precision: int
    tick_size: str
    lot_size: str
    description: str | None = None

    class Config:
        from_attributes = True


@router.get("/instruments", response_model=List[PublicInstrumentResponse])
async def list_public_instruments(
    venue: str | None = None,
    asset_class: str | None = None,
    current_user: User | None = Depends(get_current_user_optional),
) -> List[dict]:
    """
    List all public instruments available to all users.

    These instruments can be used as templates or directly in backtests
    without requiring user to create them.

    Args:
        venue: Filter by venue (optional)
        asset_class: Filter by asset class (optional)
        current_user: Optional authenticated user

    Returns:
        List of public instruments
    """
    async with async_session_maker() as session:
        query = select(Instrument).where(Instrument.is_public == True)

        if venue:
            query = query.where(Instrument.venue == venue)

        if asset_class:
            query = query.where(Instrument.asset_class == asset_class)

        query = query.order_by(Instrument.symbol, Instrument.venue)

        result = await session.execute(query)
        instruments = result.scalars().all()

        return [
            {
                "id": inst.id,
                "symbol": inst.symbol,
                "venue": inst.venue,
                "instrument_id": inst.instrument_id,
                "asset_class": inst.asset_class,
                "price_precision": inst.price_precision,
                "size_precision": inst.size_precision,
                "tick_size": inst.tick_size,
                "lot_size": inst.lot_size,
                "description": f"{inst.symbol} on {inst.venue}",
            }
            for inst in instruments
        ]


@router.get("/instruments/{instrument_id}", response_model=PublicInstrumentResponse)
async def get_public_instrument(
    instrument_id: str,
    current_user: User | None = Depends(get_current_user_optional),
) -> dict:
    """
    Get a specific public instrument by ID.

    Args:
        instrument_id: Instrument ID
        current_user: Optional authenticated user

    Returns:
        Public instrument details
    """
    async with async_session_maker() as session:
        result = await session.execute(
            select(Instrument).where(
                Instrument.id == instrument_id,
                Instrument.is_public == True,
            )
        )
        instrument = result.scalar_one_or_none()

        if not instrument:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Public instrument not found",
            )

        return {
            "id": instrument.id,
            "symbol": instrument.symbol,
            "venue": instrument.venue,
            "instrument_id": instrument.instrument_id,
            "asset_class": instrument.asset_class,
            "price_precision": instrument.price_precision,
            "size_precision": instrument.size_precision,
            "tick_size": instrument.tick_size,
            "lot_size": instrument.lot_size,
            "description": f"{instrument.symbol} on {instrument.venue}",
        }


@router.get("/datasets", response_model=List[SharedDatasetResponse])
async def list_shared_datasets(
    venue: str | None = None,
    data_type: str | None = None,
    instrument_id: str | None = None,
    current_user: User | None = Depends(get_current_user_optional),
) -> List[dict]:
    """
    List all shared/public datasets available to all users.

    These datasets can be used in backtests without requiring user to upload data.
    Datasets are stored in Parquet format and cataloged in the database.

    Args:
        venue: Filter by venue (optional)
        data_type: Filter by data type: 'bar', 'quote_tick', 'trade_tick' (optional)
        instrument_id: Filter by instrument ID (optional)
        current_user: Optional authenticated user

    Returns:
        List of shared datasets
    """
    async with async_session_maker() as session:
        query = select(SharedDataset)

        if venue:
            query = query.where(SharedDataset.venue == venue)

        if data_type:
            query = query.where(SharedDataset.data_type == data_type)

        if instrument_id:
            query = query.where(SharedDataset.instrument_id == instrument_id)

        query = query.order_by(SharedDataset.name)

        result = await session.execute(query)
        datasets = result.scalars().all()

        return [
            {
                "id": dataset.id,
                "name": dataset.name,
                "description": dataset.description,
                "instrument_id": dataset.instrument_id,
                "venue": dataset.venue,
                "data_type": dataset.data_type,
                "bar_spec": dataset.bar_spec,
                "start_date": dataset.start_date.isoformat() if dataset.start_date else None,
                "end_date": dataset.end_date.isoformat() if dataset.end_date else None,
                "row_count": dataset.row_count,
            }
            for dataset in datasets
        ]


@router.get("/datasets/{dataset_id}", response_model=SharedDatasetResponse)
async def get_shared_dataset(
    dataset_id: str,
    current_user: User | None = Depends(get_current_user_optional),
) -> dict:
    """
    Get a specific shared dataset by ID.

    Args:
        dataset_id: Dataset ID
        current_user: Optional authenticated user

    Returns:
        Shared dataset details
    """
    async with async_session_maker() as session:
        result = await session.execute(select(SharedDataset).where(SharedDataset.id == dataset_id))
        dataset = result.scalar_one_or_none()

        if not dataset:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Shared dataset not found",
            )

        return {
            "id": dataset.id,
            "name": dataset.name,
            "description": dataset.description,
            "instrument_id": dataset.instrument_id,
            "venue": dataset.venue,
            "data_type": dataset.data_type,
            "bar_spec": dataset.bar_spec,
            "start_date": dataset.start_date.isoformat() if dataset.start_date else None,
            "end_date": dataset.end_date.isoformat() if dataset.end_date else None,
            "row_count": dataset.row_count,
        }
