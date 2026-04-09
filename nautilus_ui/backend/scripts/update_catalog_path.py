# Copyright (C) 2025 Nautilus
"""Update SharedDataset.catalog_path to point to NautilusTrader catalog format.

Usage:
    uv run --active --no-sync python scripts/update_catalog_path.py --venue CFFEX
"""

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import async_session_maker
from app.models import SharedDataset


async def main() -> None:
    parser = argparse.ArgumentParser(description="Update SharedDataset catalog_path")
    parser.add_argument("--venue", type=str, default="CFFEX", help="Venue to update")
    parser.add_argument("--dry-run", action="store_true", help="Show what would be updated")
    args = parser.parse_args()

    new_path = str((Path(__file__).parent.parent / "data" / "catalog" / args.venue).absolute())

    async with async_session_maker() as session:
        session: AsyncSession

        stmt = select(SharedDataset).where(SharedDataset.venue == args.venue)
        result = await session.execute(stmt)
        datasets = result.scalars().all()

        if not datasets:
            print(f"No SharedDataset records found for venue {args.venue}")
            return

        if args.dry_run:
            print(f"[DRY RUN] Would update {len(datasets)} record(s):")
            for ds in datasets:
                print(f"  {ds.id}: {ds.catalog_path} -> {new_path}")
            return

        print(f"Updating {len(datasets)} record(s)...")

        await session.execute(
            update(SharedDataset)
            .where(SharedDataset.venue == args.venue)
            .values(catalog_path=new_path)
        )
        await session.commit()

        print(f"Updated {len(datasets)} record(s) to: {new_path}")
        print("\nNext step: Restart the backend server")


if __name__ == "__main__":
    asyncio.run(main())
