#!/usr/bin/env python3
# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2025 Nautilus
# -------------------------------------------------------------------------------------------------

"""
Script to add new shared/public datasets to the system.

This script:
1. Validates the dataset structure
2. Creates proper directory hierarchy
3. Registers the dataset in the database
4. Optionally sets up associated public instruments

Usage:
    python scripts/add_shared_dataset.py \
        --name "IO Futures Tick Data" \
        --symbol IO \
        --venue CFFEX \
        --data-type trade_tick \
        --source /path/to/parquet/files/*.parquet
"""

import argparse
import asyncio
import shutil
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from app.config import settings
from app.database import async_session_maker
from app.models import Instrument, SharedDataset
from sqlalchemy import select


def parse_args():
    parser = argparse.ArgumentParser(description="Add new shared dataset")
    parser.add_argument("--name", required=True, help="Dataset display name")
    parser.add_argument("--symbol", required=True, help="Instrument symbol (e.g., IF, IO, BTC)")
    parser.add_argument("--venue", required=True, help="Exchange venue (e.g., CFFEX, BINANCE)")
    parser.add_argument(
        "--data-type", required=True, choices=["trade_tick", "quote_tick", "bar"], help="Data type"
    )
    parser.add_argument(
        "--bar-spec", help="Bar specification (e.g., 1-HOUR-LAST), required for bar type"
    )
    parser.add_argument(
        "--source", required=True, help="Source directory or glob pattern for parquet files"
    )
    parser.add_argument("--description", help="Dataset description")
    parser.add_argument("--instrument-id", help="Nautilus instrument_id format (e.g., IF.CFFEX)")
    parser.add_argument(
        "--asset-class", default="UNKNOWN", help="Asset class (CRYPTO, FX, FUTURES, EQUITY)"
    )
    parser.add_argument("--price-precision", type=int, default=2, help="Price precision")
    parser.add_argument("--size-precision", type=int, default=0, help="Size precision")
    parser.add_argument("--tick-size", default="0.01", help="Tick size")
    parser.add_argument("--lot-size", default="1", help="Lot size")

    return parser.parse_args()


async def create_public_instrument(args) -> Instrument:
    """Create or get existing public instrument."""
    instrument_id = args.instrument_id or f"{args.symbol}.{args.venue}"

    async with async_session_maker() as session:
        # Check if instrument exists
        result = await session.execute(
            select(Instrument).where(Instrument.instrument_id == instrument_id)
        )
        existing = result.scalar_one_or_none()

        if existing:
            print(f"✓ Instrument already exists: {instrument_id}")
            # Update to public if not already
            if not existing.is_public:
                existing.is_public = True
                existing.user_id = None
                await session.commit()
                print(f"  Updated to public instrument")
            return existing

        # Create new public instrument
        instrument = Instrument(
            id=str(uuid4()),
            user_id=None,  # Public instrument
            symbol=args.symbol,
            venue=args.venue,
            instrument_id=instrument_id,
            asset_class=args.asset_class,
            price_precision=args.price_precision,
            size_precision=args.size_precision,
            tick_size=args.tick_size,
            lot_size=args.lot_size,
            is_public=True,
        )

        session.add(instrument)
        await session.commit()
        await session.refresh(instrument)

        print(f"✓ Created public instrument: {instrument_id}")
        return instrument


async def copy_parquet_files(args, dataset: SharedDataset):
    """Copy parquet files to proper directory."""
    source_path = Path(args.source)
    target_dir = Path(dataset.catalog_path) / dataset.data_type
    target_dir.mkdir(parents=True, exist_ok=True)

    # Find all parquet files
    if source_path.is_dir():
        parquet_files = list(source_path.glob("*.parquet"))
    else:
        # Assume it's a glob pattern
        parquet_files = list(Path().glob(args.source))

    print(f"\n[Copying Files]")
    print(f"  Source: {source_path}")
    print(f"  Target: {target_dir}")
    print(f"  Files found: {len(parquet_files)}")

    copied = 0
    for src_file in parquet_files:
        dst_file = target_dir / src_file.name
        if not dst_file.exists():
            shutil.copy2(str(src_file), str(dst_file))
            copied += 1
            if copied % 1000 == 0:
                print(f"  Copied {copied} files...")

    print(f"  ✓ Copied {copied} new files")

    # Count total files in directory
    total_files = len(list(target_dir.glob("*.parquet")))
    print(f"  Total files in directory: {total_files}")

    return total_files


async def create_shared_dataset(args, instrument: Instrument) -> SharedDataset:
    """Create shared dataset record."""
    # Determine catalog path
    shared_dir = Path(settings.shared_data_dir)
    catalog_path = shared_dir / args.venue / args.symbol

    # Create directory structure
    data_dir = catalog_path / args.data_type
    data_dir.mkdir(parents=True, exist_ok=True)

    async with async_session_maker() as session:
        # Check if dataset already exists
        result = await session.execute(
            select(SharedDataset).where(
                SharedDataset.symbol == args.symbol,
                SharedDataset.venue == args.venue,
                SharedDataset.data_type == args.data_type,
            )
        )
        existing = result.scalar_one_or_none()

        if existing:
            print(f"✓ Dataset already exists: {existing.name}")
            return existing

        # Create new dataset
        dataset = SharedDataset(
            id=str(uuid4()),
            name=args.name,
            description=args.description,
            instrument_id=instrument.instrument_id,
            symbol=args.symbol,
            venue=args.venue,
            data_type=args.data_type,
            bar_spec=args.bar_spec,
            catalog_path=str(catalog_path),
            file_pattern="*.parquet",
            file_count=0,  # Will be updated after copying files
        )

        session.add(dataset)
        await session.commit()
        await session.refresh(dataset)

        print(f"✓ Created shared dataset: {args.name}")
        return dataset


async def main():
    args = parse_args()

    print("=" * 80)
    print(f"Adding Shared Dataset: {args.name}")
    print("=" * 80)
    print()

    # Validate bar_spec for bar type
    if args.data_type == "bar" and not args.bar_spec:
        raise ValueError("--bar-spec is required for bar data type")

    # Step 1: Create public instrument
    print("[Step 1] Creating public instrument...")
    instrument = await create_public_instrument(args)
    print()

    # Step 2: Create shared dataset record
    print("[Step 2] Creating shared dataset record...")
    dataset = await create_shared_dataset(args, instrument)
    print()

    # Step 3: Copy parquet files
    print("[Step 3] Copying parquet files...")
    file_count = await copy_parquet_files(args, dataset)
    print()

    # Step 4: Update file count
    print("[Step 4] Updating file count...")
    async with async_session_maker() as session:
        dataset.file_count = file_count
        session.add(dataset)
        await session.commit()
    print(f"  ✓ Updated file count: {file_count}")
    print()

    # Summary
    print("=" * 80)
    print("Summary:")
    print("=" * 80)
    print(f"  Dataset: {dataset.name}")
    print(f"  Symbol: {dataset.symbol}")
    print(f"  Venue: {dataset.venue}")
    print(f"  Data Type: {dataset.data_type}")
    if dataset.bar_spec:
        print(f"  Bar Spec: {dataset.bar_spec}")
    print(f"  Catalog Path: {dataset.catalog_path}")
    print(f"  File Pattern: {dataset.file_pattern}")
    print(f"  File Count: {dataset.file_count}")
    print(f"  Full Path: {dataset.catalog_path}/{dataset.data_type}/{dataset.file_pattern}")
    print("=" * 80)


if __name__ == "__main__":
    asyncio.run(main())
