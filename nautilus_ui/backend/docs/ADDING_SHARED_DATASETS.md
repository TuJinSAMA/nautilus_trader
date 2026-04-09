# 如何添加新的公共数据集

本文档说明如何将新的数据集添加到 NautilusTrader UI 的公共数据系统中。

## 架构概览

公共数据采用以下目录结构：

```
data/shared/
├── {venue}/                    # 交易所（如 CFFEX, BINANCE）
│   └── {symbol}/              # 标的符号（如 IF, BTC-USDT）
│       └── {data_type}/       # 数据类型
│           └── *.parquet      # Parquet 数据文件
```

示例：
```
data/shared/
├── CFFEX/
│   ├── IF/                    # 沪深300股指期货
│   │   └── trade_tick/
│   │       ├── 20110406_IF1104.parquet
│   │       └── ...
│   └── IO/                    # 沪深300股指期权
│       └── trade_tick/
│           └── ...
├── BINANCE/
│   └── BTC-USDT/
│       └── bar-1-HOUR-LAST/
│           └── ...
└── FOREX/
    └── EUR-USD/
        └── quote_tick/
            └── ...
```

## 步骤 1: 准备数据文件

确保你的数据是 Parquet 格式。如果你的数据是 CSV 或 Excel，需要先转换为 Parquet。

### 数据格式要求

文件命名遵循 Nautilus 惯例：
- 逐笔数据: `YYYYMMDD_{symbol}{expiry}.parquet`
- Bar数据: `{bar_spec}_{date}.parquet`

示例：
- `20110406_IF1104.parquet` (IF期货201104合约的逐笔交易数据)
- `hourly_btc_2024_01.parquet` (BTC的小时K线数据)

## 步骤 2: 添加数据集

使用 `add_shared_dataset.py` 脚本：

### 示例 1: 添加 IO 期货数据（类似IF）

```bash
cd nautilus_ui/backend

uv run python scripts/add_shared_dataset.py \
    --name "IO Futures Tick Data" \
    --symbol IO \
    --venue CFFEX \
    --data-type trade_tick \
    --source /path/to/io_parquet_files/*.parquet \
    --description "沪深300股指期权逐笔交易数据" \
    --asset-class FUTURES \
    --price-precision 2 \
    --size-precision 0 \
    --tick-size "0.01" \
    --lot-size "1"
```

### 示例 2: 添加 BTC/USDT 小时K线数据

```bash
uv run python scripts/add_shared_dataset.py \
    --name "BTC/USDT Hourly Bars" \
    --symbol BTC-USDT \
    --venue BINANCE \
    --data-type bar \
    --bar-spec "1-HOUR-LAST" \
    --source /path/to/btc_hourly_bars/*.parquet \
    --description "币安BTC/USDT交易对1小时K线数据" \
    --asset-class CRYPTO \
    --instrument-id "BTC/USDT.BINANCE" \
    --price-precision 2 \
    --size-precision 6 \
    --tick-size "0.01" \
    --lot-size "0.000001"
```

### 示例 3: 添加外汇报价数据

```bash
uv run python scripts/add_shared_dataset.py \
    --name "EUR/USD Quote Ticks" \
    --symbol EUR-USD \
    --venue FOREX \
    --data-type quote_tick \
    --source /path/to/eurusd_quotes/*.parquet \
    --description "EUR/USD外汇实时报价数据" \
    --asset-class FX \
    --price-precision 5 \
    --size-precision 0 \
    --tick-size "0.00001" \
    --lot-size "1000"
```

## 步骤 3: 验证数据集

脚本会自动验证并输出摘要信息：

```
================================================================================
Summary:
================================================================================
  Dataset: IO Futures Tick Data
  Symbol: IO
  Venue: CFFEX
  Data Type: trade_tick
  Catalog Path: data/shared/CFFEX/IO
  File Pattern: *.parquet
  File Count: 15000
  Full Path: data/shared/CFFEX/IO/trade_tick/*.parquet
================================================================================
```

## 步骤 4: 检查数据库

验证数据已正确注册：

```bash
cd nautilus_ui/backend
uv run python -c "
from app.database import async_session_maker
from app.models import SharedDataset, Instrument
from sqlalchemy import select
import asyncio

async def check():
    async with async_session_maker() as session:
        # 检查公共工具
        result = await session.execute(select(Instrument).where(Instrument.is_public == True))
        instruments = result.scalars().all()
        print(f'公共工具: {len(instruments)}')
        for inst in instruments:
            print(f'  - {inst.instrument_id} ({inst.venue})')
        
        # 检查共享数据集
        result = await session.execute(select(SharedDataset))
        datasets = result.scalars().all()
        print(f'\n共享数据集: {len(datasets)}')
        for ds in datasets:
            print(f'  - {ds.name}')
            print(f'    Path: {ds.catalog_path}/{ds.data_type}')

asyncio.run(check())
"
```

## 步骤 5: 测试 API

通过 API 访问公共数据：

```bash
# 列出公共工具
curl http://localhost:8000/api/public/instruments

# 列出共享数据集
curl http://localhost:8000/api/public/datasets

# 按交易所过滤
curl http://localhost:8000/api/public/datasets?venue=CFFEX

# 按数据类型过滤
curl http://localhost:8000/api/public/datasets?data_type=trade_tick
```

## 数据类型说明

### trade_tick（逐笔交易数据）

包含每笔交易的详细信息：
- timestamp
- price
- size
- aggressor_side（主动方）

### quote_tick（报价数据）

包含买卖报价信息：
- timestamp
- bid_price
- ask_price
- bid_size
- ask_size

### bar（K线数据）

包含OHLCV数据，需要指定 bar_spec：

格式：`{interval}-{unit}-{price_type}`

示例：
- `1-MINUTE-LAST` - 1分钟K线，使用最新价
- `1-HOUR-LAST` - 1小时K线，使用最新价
- `1-DAY-LAST` - 日K线，使用最新价

## 手动添加（高级）

如果需要更细粒度的控制，可以手动添加：

```python
import asyncio
from pathlib import Path
from app.database import async_session_maker
from app.models import Instrument, SharedDataset
from uuid import uuid4

async def manual_add():
    async with async_session_maker() as session:
        # 1. 创建公共工具
        instrument = Instrument(
            id=str(uuid4()),
            user_id=None,
            symbol='IO',
            venue='CFFEX',
            instrument_id='IO.CFFEX',
            asset_class='FUTURES',
            price_precision=2,
            size_precision=0,
            tick_size='0.01',
            lot_size='1',
            is_public=True,
        )
        session.add(instrument)
        
        # 2. 创建共享数据集记录
        dataset = SharedDataset(
            id=str(uuid4()),
            name='IO Futures Tick Data',
            description='沪深300股指期权逐笔交易数据',
            instrument_id='IO.CFFEX',
            symbol='IO',
            venue='CFFEX',
            data_type='trade_tick',
            bar_spec=None,
            catalog_path='data/shared/CFFEX/IO',
            file_pattern='*.parquet',
            file_count=15000,
        )
        session.add(dataset)
        
        await session.commit()

asyncio.run(manual_add())
```

## 常见问题

### Q: 数据文件很大，如何优化？

A: 使用 Parquet 格式并按日期分区。Nautilus 的 `ParquetDataCatalog` 支持高效查询。

### Q: 如何更新现有数据集？

A: 直接将新文件放入对应目录，然后更新 `file_count`：

```python
from sqlalchemy import update
from app.models import SharedDataset

await session.execute(
    update(SharedDataset)
    .where(SharedDataset.symbol == 'IF')
    .values(file_count=新的文件数)
)
```

### Q: 如何删除数据集？

A: 
1. 删除数据库记录
2. 删除文件目录

```bash
# 删除数据库记录
uv run python -c "
from app.database import async_session_maker
from app.models import SharedDataset
from sqlalchemy import delete
import asyncio

async def delete():
    async with async_session_maker() as session:
        await session.execute(delete(SharedDataset).where(SharedDataset.symbol == 'IF'))
        await session.commit()

asyncio.run(delete())
"

# 删除文件
rm -rf data/shared/CFFEX/IF
```

## 下一步

- 在回测中使用公共数据集
- 添加更多交易所和数据类型
- 设置数据更新计划任务