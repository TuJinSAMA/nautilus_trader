#!/usr/bin/env python3
# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2025 Nautilus
# -------------------------------------------------------------------------------------------------

"""
Script to reorganize shared data files into proper directory structure.

This script:
1. Creates proper directory structure: data/shared/{venue}/{symbol}/{data_type}/
2. Moves parquet files to appropriate locations
3. Updates database records with new catalog_path
"""

import asyncio
import re
from pathlib import Path
from shutil import move
from sqlalchemy import update

from app.config import settings
from app.database import async_session_maker, Base, engine
from app.models import Instrument, SharedDataset


# Parse instrument from filename
# Pattern: YYYYMMDD_{symbol}{expiry}.parquet
# Example: 20110406_IF1104.parquet -> symbol=IF
FILENAME_PATTERN = re.compile(r"\d{8}_([A-Z]+)\d{4}\.parquet")


def parse_symbol_from_filename(filename: str) -> str | None:
    """Extract symbol from parquet filename."""
    match = FILENAME_PATTERN.match(filename)
    if match:
        return match.group(1)
    return None


async def reorganize_shared_data():
    """Reorganize shared data files into proper directory structure."""
    print("=" * 80)
    print("Reorganizing Shared Data Files")
    print("=" * 80)
    print()

    shared_dir = Path(settings.shared_data_dir)
    temp_dir = shared_dir / "_temp_old_files"

    # Step 1: Identify files to move
    print("[Step 1] Identifying files to reorganize...")
    parquet_files = list(shared_dir.glob("*.parquet"))
    print(f"Found {len(parquet_files)} parquet files in {shared_dir}")

    if not parquet_files:
        print("No files to reorganize.")
        return

    # Group files by symbol
    file_groups: dict[str, list[Path]] = {}

    for file_path in parquet_files:
        symbol = parse_symbol_from_filename(file_path.name)
        if symbol:
            if symbol not in file_groups:
                file_groups[symbol] = []
            file_groups[symbol].append(file_path)
        else:
            print(f"Warning: Could not parse symbol from {file_path.name}")

    print(f"Found {len(file_groups)} unique symbols: {list(file_groups.keys())}")
    print()

    # Step 2: Create directory structure and move files
    print("[Step 2] Creating directory structure and moving files...")

    moved_files = {}

    for symbol, files in file_groups.items():
        # Determine venue (for now, assume CFFEX for IF and similar futures)
        venue = "CFFEX" if symbol in ["IF", "IC", "IH", "IM", "IO"] else "UNKNOWN"
        data_type = "trade_tick"  # Default for futures tick data

        # Create directory: data/shared/{venue}/{symbol}/{data_type}/
        target_dir = shared_dir / venue / symbol / data_type
        target_dir.mkdir(parents=True, exist_ok=True)

        print(f"\n{symbol} ({len(files)} files):")
        print(f"  Source: {shared_dir}")
        print(f"  Target: {target_dir}")

        # Move files
        for file_path in files:
            target_path = target_dir / file_path.name
            if not target_path.exists():
                move(str(file_path), str(target_path))
                print(f"  ✓ {file_path.name}")
            else:
                print(f"  ⊗ {file_path.name} (already exists)")

        moved_files[symbol] = {
            "venue": venue,
            "data_type": data_type,
            "catalog_path": str(target_dir.parent),  # data/shared/{venue}/{symbol}
            "file_count": len(files),
            "files": [f.name for f in files[:3]],  # First 3 for preview
        }

    print()

    # Step 3: Update database records
    print("[Step 3] Updating database records...")
    async with async_session_maker() as session:
        for symbol, info in moved_files.items():
            # Update dataset record
            result = await session.execute(
                update(SharedDataset)
                .where(SharedDataset.symbol == symbol)
                .values(
                    catalog_path=info["catalog_path"],
                    file_pattern="*.parquet",
                    file_count=info["file_count"],
                )
            )

            if result.rowcount > 0:
                print(f"✓ Updated {symbol}: {info['catalog_path']}")
            else:
                print(f"⊗ No record found for {symbol}")

        await session.commit()

    print()

    # Step 4: Verify
    print("[Step 4] Verifying reorganization...")
    async with async_session_maker() as session:
        from sqlalchemy import select

        result = await session.execute(select(SharedDataset))
        datasets = result.scalars().all()

        print(f"\n{len(datasets)} dataset(s) in database:")
        for ds in datasets:
            print(f"  - {ds.name}")
            print(f"    Symbol: {ds.symbol}")
            print(f"    Venue: {ds.venue}")
            print(f"    Data Type: {ds.data_type}")
            print(f"    Catalog Path: {ds.catalog_path}")
            print(f"    File Count: {ds.file_count}")

    print()
    print("=" * 80)
    print("Reorganization complete!")
    print("=" * 80)
    print()
    print("New directory structure:")
    print(f"  {shared_dir}/")
    for symbol, info in moved_files.items():
        print(f"    {info['venue']}/")
        print(f"      {symbol}/")
        print(f"        {info['data_type']}/")
        print(f"          (contains {info['file_count']} parquet files)")


if __name__ == "__main__":
    asyncio.run(reorganize_shared_data())
