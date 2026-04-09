#!/usr/bin/env python3
# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2025 Nautilus
# -------------------------------------------------------------------------------------------------

"""
Script to initialize shared/public data from examples directory.

This script:
1. Copies Parquet data from examples/data_conversion/data/parquet to data/shared/
2. Creates public instrument definitions in the database
3. Registers shared datasets in the database
"""

import asyncio
import shutil
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import async_session_maker, Base, engine
from app.models import Instrument, SharedDataset


# Configuration
# Find examples directory (relative to project root)
SCRIPT_DIR = Path(__file__).parent
PROJECT_ROOT = SCRIPT_DIR.parent.parent.parent  # backend/nautilus_ui/nautilus_trader
EXAMPLES_DATA_DIR = PROJECT_ROOT / "examples/data_conversion/data/parquet"
SHARED_DATA_DIR = Path(settings.shared_data_dir)


# Public instruments to register
PUBLIC_INSTRUMENTS = [
    {
        "symbol": "IF",
        "venue": "CFFEX",
        "instrument_id": "IF.CFFEX",
        "asset_class": "FUTURES",
        "price_precision": 2,
        "size_precision": 0,
        "tick_size": "0.2",
        "lot_size": "1",
        "description": "CSI 300 Stock Index Futures (中国沪深300股指期货)",
    },
    # Add more public instruments here
]


def copy_parquet_data() -> None:
    """Copy Parquet files from examples to shared data directory."""
    if not EXAMPLES_DATA_DIR.exists():
        print(f"Examples data directory not found: {EXAMPLES_DATA_DIR}")
        return

    # Create shared data directory
    SHARED_DATA_DIR.mkdir(parents=True, exist_ok=True)

    # Copy Parquet files
    copied_count = 0
    for parquet_file in EXAMPLES_DATA_DIR.glob("*.parquet"):
        dest_file = SHARED_DATA_DIR / parquet_file.name
        if not dest_file.exists():
            shutil.copy2(parquet_file, dest_file)
            copied_count += 1
            print(f"Copied: {parquet_file.name}")

    print(f"\nCopied {copied_count} Parquet files to {SHARED_DATA_DIR}")


async def create_public_instruments(session: AsyncSession) -> list[Instrument]:
    """Create public instrument definitions in the database."""
    instruments = []

    for inst_data in PUBLIC_INSTRUMENTS:
        # Check if instrument already exists
        result = await session.execute(
            select(Instrument).where(Instrument.instrument_id == inst_data["instrument_id"])
        )
        existing = result.scalar_one_or_none()

        if existing:
            print(f"Instrument already exists: {inst_data['instrument_id']}")
            instruments.append(existing)
            continue

        # Create new public instrument
        instrument = Instrument(
            id=str(uuid4()),
            user_id=None,  # No owner for public instruments
            symbol=inst_data["symbol"],
            venue=inst_data["venue"],
            instrument_id=inst_data["instrument_id"],
            asset_class=inst_data["asset_class"],
            price_precision=inst_data["price_precision"],
            size_precision=inst_data["size_precision"],
            tick_size=inst_data["tick_size"],
            lot_size=inst_data["lot_size"],
            is_public=True,
        )

        session.add(instrument)
        instruments.append(instrument)
        print(f"Created public instrument: {inst_data['instrument_id']}")

    await session.commit()
    return instruments


async def register_shared_datasets(session: AsyncSession) -> None:
    """Register shared datasets in the database."""
    # For IF futures, we will register aggregated bar data
    # This is a simplified example - in production, you'd parse the Parquet files
    # to extract actual metadata

    instrument_id = "IF.CFFEX"
    dataset_name = "IF Futures Tick Data (2011)"

    # Check if dataset already exists
    result = await session.execute(select(SharedDataset).where(SharedDataset.name == dataset_name))
    existing = result.scalar_one_or_none()

    if existing:
        print(f"Dataset already exists: {dataset_name}")
        return

    # Register shared dataset
    dataset = SharedDataset(
        id=str(uuid4()),
        name=dataset_name,
        description="CSI 300 Stock Index Futures tick data from China Financial Futures Exchange (2011)",
        instrument_id=instrument_id,
        venue="CFFEX",
        data_type="trade_tick",
        bar_spec=None,  # Raw tick data
        file_path=str(SHARED_DATA_DIR),
        start_date=datetime(2011, 4, 6),
        end_date=datetime(2011, 4, 15),  # Based on the example files
        row_count=None,  # Unknown until we parse the files
    )

    session.add(dataset)
    await session.commit()
    print(f"Registered shared dataset: {dataset_name}")


async def main() -> None:
    """Initialize shared data."""
    print("=" * 80)
    print("Initializing Shared/Public Data")
    print("=" * 80)
    print()

    # Step 1: Copy Parquet data
    print("[Step 1] Copying Parquet data...")
    copy_parquet_data()
    print()

    # Step 2: Create database tables
    print("[Step 2] Creating database tables...")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    print("Tables created/verified")
    print()

    # Step 3: Create public instruments
    print("[Step 3] Creating public instruments...")
    async with async_session_maker() as session:
        await create_public_instruments(session)
    print()

    # Step 4: Register shared datasets
    print("[Step 4] Registering shared datasets...")
    async with async_session_maker() as session:
        await register_shared_datasets(session)
    print()

    print("=" * 80)
    print("Shared data initialization complete!")
    print("=" * 80)


if __name__ == "__main__":
    asyncio.run(main())
