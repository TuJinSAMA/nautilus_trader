# Shared/Public Data System

This document explains how NautilusTrader UI handles shared/public data that is accessible to all users.

## Overview

The system supports two types of data:

1. **Private User Data** (`data/user_{id}/`): Data uploaded by individual users, isolated by user ID
2. **Shared Public Data** (`data/shared/`): Pre-loaded public datasets available to all users

## Architecture

### Database Models

#### Public Instruments (`is_public=True`)

- `Instrument` model has an `is_public` boolean field
- Public instruments have `user_id=NULL` (no owner)
- All users can view and use public instruments
- Only system admins can create/modify public instruments

#### Shared Datasets (`SharedDataset` model)

```python
class SharedDataset(Base):
    id: str                        # UUID
    name: str                      # Human-readable name
    description: str               # Dataset description
    instrument_id: str             # Associated instrument
    venue: str                     # Trading venue
    data_type: str                 # 'bar', 'quote_tick', 'trade_tick'
    bar_spec: str                  # Bar specification (e.g., '1-HOUR-LAST')
    file_path: str                 # Path to Parquet files
    start_date: datetime           # Data start date
    end_date: datetime             # Data end date
    row_count: int                 # Number of rows
    created_at: datetime           # Creation timestamp
```

### Data Directory Structure

```
data/
├── shared/                       # Public shared data
│   ├── 20110406_IF1104.parquet
│   ├── 20110407_IF1104.parquet
│   └── ...
├── uploads/                      # User uploaded files
│   ├── user_123/                 # User 123's uploads
│   │   └── abc123.csv
│   └── user_456/                 # User 456's uploads
│       └── def456.xlsx
└── user_123/                     # User 123's Parquet catalog
    └── (ParquetDataCatalog)
```

## API Endpoints

### Public Data API (no authentication required)

#### List Public Instruments

```http
GET /api/public/instruments
GET /api/public/instruments?venue=BINANCE&asset_class=CRYPTO
```

Response:
```json
[
  {
    "id": "uuid",
    "symbol": "IF",
    "venue": "CFFEX",
    "instrument_id": "IF.CFFEX",
    "asset_class": "FUTURES",
    "price_precision": 2,
    "size_precision": 0,
    "tick_size": "0.2",
    "lot_size": "1",
    "description": "CSI 300 Stock Index Futures"
  }
]
```

#### Get Public Instrument

```http
GET /api/public/instruments/{instrument_id}
```

#### List Shared Datasets

```http
GET /api/public/datasets
GET /api/public/datasets?venue=CFFEX&data_type=trade_tick
```

Response:
```json
[
  {
    "id": "uuid",
    "name": "IF Futures Tick Data (2011)",
    "description": "CSI 300 Stock Index Futures tick data from China Financial Futures Exchange (2011)",
    "instrument_id": "IF.CFFEX",
    "venue": "CFFEX",
    "data_type": "trade_tick",
    "bar_spec": null,
    "start_date": "2011-04-06T00:00:00",
    "end_date": "2011-04-15T00:00:00",
    "row_count": null
  }
]
```

#### Get Shared Dataset

```http
GET /api/public/datasets/{dataset_id}
```

## Initializing Shared Data

### Step 1: Run Database Migration

```bash
cd nautilus_ui/backend
alembic upgrade head
```

This creates:
- `is_public` column in `instruments` table
- `shared_datasets` table

### Step 2: Initialize Shared Data

```bash
cd nautilus_ui/backend
python scripts/init_shared_data.py
```

This script:

1. **Copies Parquet files** from `examples/data_conversion/data/parquet/` to `data/shared/`
2. **Creates public instruments** in the database (IF futures, etc.)
3. **Registers shared datasets** in the `shared_datasets` table

### Step 3: Verify

```bash
# Check API endpoint
curl http://localhost:8000/api/public/instruments

# Check shared datasets
curl http://localhost:8000/api/public/datasets
```

## Usage in Backtests

### Using Public Instruments

Users can reference public instruments when creating backtests:

```python
from app.models import Instrument
from sqlalchemy import select

# Get public instrument
async with session() as session:
    result = await session.execute(
        select(Instrument).where(
            Instrument.instrument_id == "IF.CFFEX",
            Instrument.is_public == True
        )
    )
    public_instrument = result.scalar_one()
```

### Using Shared Data in Backtest Config

When running backtests, users can choose between personal data or shared data:

```python
from app.models import SharedDataset

# Get shared dataset
async with session() as session:
    result = await session.execute(
        select(SharedDataset).where(SharedDataset.instrument_id == "IF.CFFEX")
    )
    shared_data = result.scalar_one()

# Use in backtest config
data_config = BacktestDataConfig(
    data_type=shared_data.data_type,
    catalog_path=shared_data.file_path,  # Points to data/shared/
    instrument_id=shared_data.instrument_id,
    bar_spec=shared_data.bar_spec,
)
```

## Multiple Users and Data Isolation

The system ensures proper data isolation:

- **Private data**: `data/user_{id}/` - Only accessible by the owning user
- **Shared data**: `data/shared/` - Accessible by all users (read-only)
- **Database**: Private records have `user_id`, public records have `user_id=NULL` and `is_public=True`

## Adding New Shared Datasets

To add new shared datasets:

1. **Place data files** in `data/shared/`

2. **Run initialization script** with updated configuration:

```python
# Edit scripts/init_shared_data.py
PUBLIC_INSTRUMENTS = [
    {
        "symbol": "BTC",
        "venue": "BINANCE",
        "instrument_id": "BTC/USDT.BINANCE",
        "asset_class": "CRYPTO",
        # ...
    },
]

# Add dataset registration
async def register_shared_datasets(session: AsyncSession) -> None:
    # Add your dataset metadata
    dataset = SharedDataset(
        name="BTC/USDT Minute Bars (2024)",
        instrument_id="BTC/USDT.BINANCE",
        # ...
    )
```

3. **Re-run initialization**:

```bash
python scripts/init_shared_data.py
```

## Security Considerations

- **Public data is read-only**: Users cannot modify or delete public datasets
- **No user authentication required**: Public endpoints don't require JWT tokens
- **File permissions**: `data/shared/` should be readable by application, not writable by users
- **Validation**: All shared data references are validated before backtest execution

## Future Enhancements

Planned improvements:

1. **Data versioning**: Track dataset versions and allow updates
2. **Access control**: Finer-grained permissions for shared data
3. **Data caching**: Cache frequently accessed shared data in memory
4. **Streaming**: Support real-time streaming data sources
5. **Data marketplace**: Allow users to share/sell their datasets