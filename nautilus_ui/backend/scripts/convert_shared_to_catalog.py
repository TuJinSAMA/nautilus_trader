# Copyright (C) 2025 Nautilus
"""
One-time conversion script: raw shared parquet → NautilusTrader ParquetDataCatalog format.

Input:  data/shared/CFFEX/IF/trade_tick/{YYYYMMDD}_{symbol}.parquet
        Schema: instrument_id, ts_event, bid_price, ask_price, bid_size, ask_size, ...

Output: data/catalog/CFFEX/data/quotetick/{symbol}.CFFEX/{ts_start}-{ts_end}.parquet
        Standard NautilusTrader QuoteTick Arrow schema

Usage:
    # Convert only 2024 files (skips already-converted contracts):
    uv run --active --no-sync python scripts/convert_shared_to_catalog.py --year 2024

    # Convert all files (skips existing):
    uv run --active --no-sync python scripts/convert_shared_to_catalog.py

    # Force re-convert all files (overwrite existing):
    uv run --active --no-sync python scripts/convert_shared_to_catalog.py --force

    # Convert a specific contract:
    uv run --active --no-sync python scripts/convert_shared_to_catalog.py --symbol IF2409

    # Dry run (show what would be converted):
    uv run --active --no-sync python scripts/convert_shared_to_catalog.py --dry-run
"""

import argparse
import sys
from collections import defaultdict
from pathlib import Path

import pyarrow.parquet as pq

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

SOURCE_DIR = Path("data/shared/CFFEX/IF/trade_tick")
CATALOG_ROOT = Path("data/catalog/CFFEX")
VENUE = "CFFEX"


def create_if_instrument(symbol: str):
    """Create a NautilusTrader FuturesContract for an IF futures contract."""
    import re
    import time
    from datetime import datetime, timezone
    from decimal import Decimal

    from nautilus_trader.model.currencies import CNY
    from nautilus_trader.model.enums import AssetClass
    from nautilus_trader.model.identifiers import InstrumentId, Symbol, Venue
    from nautilus_trader.model.instruments import FuturesContract
    from nautilus_trader.model.objects import Price, Quantity

    instrument_id = InstrumentId(symbol=Symbol(symbol), venue=Venue(VENUE))

    match = re.match(r"IF(\d{2})(\d{2})", symbol)
    if match:
        year = int(match.group(1))
        month = int(match.group(2))
        full_year = 1900 + year if year >= 50 else 2000 + year
        expiration_dt = datetime(full_year, month, 15, 15, 0, 0, tzinfo=timezone.utc)
        expiration_ns = int(expiration_dt.timestamp() * 1_000_000_000)
        activation_dt = datetime(full_year - 1, 12, 1, 9, 0, 0, tzinfo=timezone.utc)
        activation_ns = int(activation_dt.timestamp() * 1_000_000_000)
    else:
        activation_ns = 0
        expiration_ns = time.time_ns() + 365 * 24 * 60 * 60 * 1_000_000_000

    return FuturesContract(
        instrument_id=instrument_id,
        raw_symbol=Symbol(symbol),
        asset_class=AssetClass.INDEX,
        exchange=VENUE,
        currency=CNY,
        price_precision=1,
        price_increment=Price.from_str("0.2"),
        multiplier=Quantity.from_int(300),
        lot_size=Quantity.from_int(1),
        underlying="IF",
        activation_ns=activation_ns,
        expiration_ns=expiration_ns,
        ts_event=activation_ns,
        ts_init=activation_ns,
    )


def check_existing_catalog_data(symbol: str) -> bool:
    """Check if catalog already has data for this symbol.

    Returns True if data exists, False otherwise.
    """
    catalog_path = CATALOG_ROOT / "data" / "quotetick" / f"{symbol}.{VENUE}"
    if not catalog_path.exists():
        return False

    parquet_files = list(catalog_path.glob("*.parquet"))
    return len(parquet_files) > 0


def convert_files(
    files: list[Path], dry_run: bool = False, skip_existing: bool = True
) -> dict[str, int]:
    """Convert a list of raw parquet files to catalog format.

    Args:
        files: List of parquet files to convert
        dry_run: If True, only show what would be converted
        skip_existing: If True, skip symbols that already have data in catalog

    Returns dict of {instrument_id: rows_written}.
    """
    from nautilus_trader.model.data import QuoteTick
    from nautilus_trader.model.identifiers import InstrumentId
    from nautilus_trader.model.objects import Price, Quantity
    from nautilus_trader.persistence.catalog import ParquetDataCatalog

    files_by_symbol: dict[str, list[Path]] = defaultdict(list)
    for f in files:
        parts = f.stem.split("_", 1)
        if len(parts) != 2:
            print(f"  [SKIP] unexpected filename: {f.name}")
            continue
        symbol = parts[1]
        files_by_symbol[symbol].append(f)

    if dry_run:
        print(f"[DRY RUN] Would convert {len(files)} files for {len(files_by_symbol)} contracts:")
        for sym, flist in sorted(files_by_symbol.items()):
            existing = check_existing_catalog_data(sym)
            status = "(EXISTS, would skip)" if existing and skip_existing else ""
            print(f"  {sym}.{VENUE}: {len(flist)} files {status}")
        return {}

    catalog = ParquetDataCatalog(str(CATALOG_ROOT.absolute()))
    rows_written: dict[str, int] = {}
    skipped_symbols: list[str] = []

    for symbol, sym_files in sorted(files_by_symbol.items()):
        instrument_id_str = f"{symbol}.{VENUE}"

        if skip_existing and check_existing_catalog_data(symbol):
            print(f"  [SKIP] {instrument_id_str}: already exists in catalog")
            skipped_symbols.append(instrument_id_str)
            continue

        instrument_id = InstrumentId.from_str(instrument_id_str)
        print(f"  Converting {instrument_id_str}: {len(sym_files)} files ...", end="", flush=True)

        all_ticks: list[QuoteTick] = []
        for f in sorted(sym_files):
            df = pq.read_table(f).to_pandas()
            df = df[df["instrument_id"] == symbol]
            if df.empty:
                continue

            for _, row in df.iterrows():
                try:
                    tick = QuoteTick(
                        instrument_id=instrument_id,
                        bid_price=Price(row["bid_price"], precision=1),
                        ask_price=Price(row["ask_price"], precision=1),
                        bid_size=Quantity(row["bid_size"], precision=0),
                        ask_size=Quantity(row["ask_size"], precision=0),
                        ts_event=int(row["ts_event"]),
                        ts_init=int(row["ts_event"]),
                    )
                    all_ticks.append(tick)
                except Exception:
                    continue

        if not all_ticks:
            print(" 0 ticks, skipped")
            continue

        all_ticks.sort(key=lambda x: x.ts_init)

        try:
            catalog.write_data(all_ticks)

            instrument = create_if_instrument(symbol)
            catalog.write_data([instrument])

            rows_written[instrument_id_str] = len(all_ticks)
            print(f" {len(all_ticks):,} ticks written")
        except ValueError as e:
            if "non-disjoint intervals" in str(e):
                print(f" [ERROR] Time interval conflict")
                print(f"\n         Catalog already has partial data for {instrument_id_str}")
                print(f"         New data time range overlaps with existing data.")
                print(f"\n         Solutions:")
                print(f"           1. Re-run with --force to overwrite all data")
                print(
                    f"           2. Or manually delete: rm -rf {CATALOG_ROOT}/data/quotetick/{symbol}.{VENUE}"
                )
                print(
                    f"              Then re-run this script (will skip already-converted symbols)"
                )
                continue
            raise

    if skipped_symbols:
        print(f"\nSkipped {len(skipped_symbols)} existing contracts: {', '.join(skipped_symbols)}")

    return rows_written


def main() -> None:
    parser = argparse.ArgumentParser(description="Convert shared parquet to NautilusTrader catalog")
    parser.add_argument("--year", type=int, help="Only convert files from this year (e.g. 2024)")
    parser.add_argument("--symbol", type=str, help="Only convert a specific contract (e.g. IF2409)")
    parser.add_argument("--dry-run", action="store_true", help="Show what would be converted")
    parser.add_argument(
        "--force",
        action="store_true",
        help="Force re-conversion even if catalog data exists (disables --skip-existing)",
    )
    args = parser.parse_args()

    if not SOURCE_DIR.exists():
        print(f"ERROR: Source directory not found: {SOURCE_DIR.absolute()}")
        sys.exit(1)

    all_files = sorted(SOURCE_DIR.glob("*.parquet"))
    print(f"Found {len(all_files)} total files in {SOURCE_DIR}")

    if args.year:
        all_files = [f for f in all_files if f.stem.startswith(str(args.year))]
        print(f"Filtered to {len(all_files)} files for year {args.year}")

    if args.symbol:
        all_files = [f for f in all_files if f.stem.endswith(f"_{args.symbol}")]
        print(f"Filtered to {len(all_files)} files for symbol {args.symbol}")

    if not all_files:
        print("No files to convert.")
        return

    CATALOG_ROOT.mkdir(parents=True, exist_ok=True)
    print(f"Output catalog: {CATALOG_ROOT.absolute()}")
    print()

    skip_existing = not args.force
    rows = convert_files(all_files, dry_run=args.dry_run, skip_existing=skip_existing)

    if not args.dry_run:
        total = sum(rows.values())
        print()
        if args.force:
            print(f"Done. Force-converted {len(rows)} contracts, {total:,} total ticks.")
        else:
            print(f"Done. Converted {len(rows)} contracts, {total:,} total ticks.")
        print()
        print("Next steps:")
        print("  1. Update SharedDataset.catalog_path in DB to point to new catalog")
        print(f"     New path: {CATALOG_ROOT.absolute()}")
        print("  2. Restart the backend server")


if __name__ == "__main__":
    main()
