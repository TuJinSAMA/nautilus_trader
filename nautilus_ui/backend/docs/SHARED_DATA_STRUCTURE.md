# Shared Data Directory Structure

## Directory Layout

```
data/shared/
├── {venue}/                    # 交易所目录（大写）
│   └── {symbol}/              # 标的符号目录（如 IF, IO, BTC-USDT）
│       └── {data_type}/       # 数据类型目录（trade_tick, quote_tick, bar-{bar_spec}）
│           └── *.parquet      # Parquet 数据文件
```

## Examples

```
data/shared/
├── CFFEX/                     # 中国金融期货交易所
│   ├── IF/                    # 沪深300股指期货
│   │   └── trade_tick/        # 逐笔成交数据
│   │       ├── 20110406_IF1104.parquet
│   │       ├── 20110407_IF1104.parquet
│   │       └── ...
│   └── IO/                    # 沪深300股指期权
│       └── trade_tick/
│           ├── 20210101_IO2101.parquet
│           └── ...
├── BINANCE/                   # 币安交易所
│   └── BTC-USDT/              # BTC/USDT 交易对
│       └── bar-1-HOUR-LAST/   # 1小时K线数据
│           ├── 2024_01.parquet
│           └── ...
└── FOREX/                     # 外汇市场
    └── EUR-USD/
        └── quote_tick/
            └── ...
```

## Database Schema

### SharedDataset Model

```python
class SharedDataset(Base):
    id: str
    name: str                               # 显示名称
    description: str                        # 数据集描述
    
    # Instrument info
    instrument_id: str                      # Nautilus instrument_id 格式: "IF.CFFEX"
    symbol: str                             # 标的符号: "IF"
    venue: str                               # 交易所: "CFFEX"
    
    # Data type info
    data_type: str                          # "trade_tick", "quote_tick", "bar"
    bar_spec: str                           # Bar规格: "1-HOUR-LAST" (仅bar类型)
    
    # File paths
    catalog_path: str                       # ParquetDataCatalog路径: "data/shared/CFFEX/IF"
    file_pattern: str                       # 文件匹配模式: "*.parquet"
    
    # Metadata
    start_date: datetime                    # 数据开始日期
    end_date: datetime                      # 数据结束日期
    row_count: int                          # 数据行数
    file_count: int                         # 文件数量
    
    created_at: datetime
```

## Usage Example

### 1. Adding New Dataset

When adding a new dataset (e.g., IO futures), the system will:

1. Create directory structure: `data/shared/CFFEX/IO/trade_tick/`
2. Move files to the correct location
3. Register in database with proper `catalog_path`

### 2. Query Shared Data

```python
from app.models import SharedDataset

# Get all IF datasets
dataset = session.execute(
    select(SharedDataset).where(
        SharedDataset.venue == "CFFEX",
        SharedDataset.symbol == "IF"
    )
).scalar_one()

# Use in backtest
catalog = ParquetDataCatalog(dataset.catalog_path)
```

## Migration Plan

1. Backup current data
2. Create new directory structure
3. Move files to proper locations
4. Update database records
5. Verify data integrity