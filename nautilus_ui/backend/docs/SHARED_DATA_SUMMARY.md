# 公共数据系统完整指南

## 📋 系统架构

### 数据库设计

#### 1. Instrument（工具）模型

```python
class Instrument:
    id: str
    user_id: str | None        # NULL 表示公共工具
    symbol: str                 # IF, BTC-USDT
    venue: str                  # CFFEX, BINANCE
    instrument_id: str          # IF.CFFEX, BTC/USDT.BINANCE
    asset_class: str            # CRYPTO, FX, FUTURES, EQUITY
    price_precision: int
    size_precision: int
    tick_size: str
    lot_size: str
    is_public: bool             # True = 公共工具
    created_at: datetime
```

**关键特性**：
- `is_public=True` + `user_id=NULL` = 公共工具
- `is_public=False` + `user_id={id}` = 用户私有工具

#### 2. SharedDataset（共享数据集）模型

```python
class SharedDataset:
    id: str
    name: str                   # 显示名称
    description: str
    
    # 工具信息
    instrument_id: str          # 关联的 instrument_id
    symbol: str                 # IF, BTC-USDT
    venue: str                  # CFFEX, BINANCE
    
    # 数据类型
    data_type: str              # 'trade_tick', 'quote_tick', 'bar'
    bar_spec: str               # '1-HOUR-LAST' (仅 bar 类型)
    
    # 文件路径
    catalog_path: str           # data/shared/{venue}/{symbol}
    file_pattern: str           # *.parquet
    
    # 元数据
    start_date: datetime
    end_date: datetime
    row_count: int
    file_count: int
    created_at: datetime
```

### 目录结构

```
data/
├── shared/                    # 公共共享数据（所有用户可访问）
│   ├── CFFEX/
│   │   ├── IF/
│   │   │   └── trade_tick/
│   │   │       └── *.parquet
│   │   └── IO/
│   │       └── trade_tick/
│   │           └── *.parquet
│   └── BINANCE/
│       └── BTC-USDT/
│           └── bar-1-HOUR-LAST/
│               └── *.parquet
├── uploads/                   # 用户上传的临时文件
│   ├── user_123/
│   │   └── abc123.csv
│   └── user_456/
│       └── def456.xlsx
└── user_123/                  # 用户私有的 Parquet catalog
    └── (ParquetDataCatalog)
```

## 🚀 快速开始

### 1. 查看公共工具

```bash
curl http://localhost:8000/api/public/instruments
```

响应：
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
    "description": "沪深300股指期货"
  }
]
```

### 2. 查看共享数据集

```bash
curl http://localhost:8000/api/public/datasets
```

响应：
```json
[
  {
    "id": "uuid",
    "name": "IF Futures Tick Data (2011)",
    "description": "沪深300股指期货逐笔交易数据",
    "instrument_id": "IF.CFFEX",
    "symbol": "IF",
    "venue": "CFFEX",
    "data_type": "trade_tick",
    "bar_spec": null,
    "catalog_path": "data/shared/CFFEX/IF",
    "file_pattern": "*.parquet",
    "file_count": 14420,
    "start_date": "2011-04-06",
    "end_date": "2011-04-15"
  }
]
```

### 3. 添加新数据集

```bash
cd nautilus_ui/backend

# 添加 IO 期货数据
uv run python scripts/add_shared_dataset.py \
    --name "IO Futures Tick Data" \
    --symbol IO \
    --venue CFFEX \
    --data-type trade_tick \
    --source /path/to/io_data/*.parquet \
    --description "沪深300股指期权逐笔交易数据" \
    --asset-class FUTURES
```

## 🔧 API 端点

### 公共端点（无需认证）

| 端点 | 方法 | 描述 |
|------|------|------|
| `/api/public/instruments` | GET | 列出所有公共工具 |
| `/api/public/instruments/{id}` | GET | 获取特定公共工具 |
| `/api/public/datasets` | GET | 列出所有共享数据集 |
| `/api/public/datasets/{id}` | GET | 获取特定共享数据集 |

### 查询参数

**GET /api/public/instruments**
- `venue`: 按交易所过滤
- `asset_class`: 按资产类别过滤

**GET /api/public/datasets**
- `venue`: 按交易所过滤
- `data_type`: 按数据类型过滤
- `instrument_id`: 按工具ID过滤

## 📊 使用示例

### 在回测中使用公共数据

```python
from app.models import SharedDataset
from nautilus_trader.persistence.catalog import ParquetDataCatalog

# 获取共享数据集
dataset = await session.execute(
    select(SharedDataset).where(
        SharedDataset.symbol == 'IF',
        SharedDataset.venue == 'CFFEX'
    )
).scalar_one()

# 创建 data catalog
catalog = ParquetDataCatalog(dataset.catalog_path)

# 在回测中使用
from nautilus_trader.backtest.node import BacktestNode

data_config = BacktestDataConfig(
    data_type=dataset.data_type,
    catalog_path=dataset.catalog_path,
    instrument_id=dataset.instrument_id,
    bar_spec=dataset.bar_spec,  # 仅用于 bar 类型
)

node = BacktestNode(configs=[...])
# ... 运行回测
```

## 🔒 安全性

1. **公共数据只读**：用户无法修改或删除公共数据
2. **无需认证**：公共 API 端点不需要 JWT token
3. **文件权限**：`data/shared/` 目录由应用管理，用户无写权限
4. **数据隔离**：私有数据在独立的 `data/user_{id}/` 目录

## 📁 文件数量和大小

当前系统包含：

```
公共数据集: 1 个
  - IF 期货逐笔数据
  - 文件数: 14,420 个
  - 交易所: CFFEX
  - 目录: data/shared/CFFEX/IF/trade_tick/
```

## 🛠️ 维护

### 更新文件计数

```python
from app.database import async_session_maker
from app.models import SharedDataset
from sqlalchemy import update
from pathlib import Path

async def update_file_count():
    async with async_session_maker() as session:
        catalog_path = Path("data/shared/CFFEX/IF")
        file_count = len(list((catalog_path / "trade_tick").glob("*.parquet")))
        
        await session.execute(
            update(SharedDataset)
            .where(SharedDataset.symbol == 'IF')
            .values(file_count=file_count)
        )
        await session.commit()
```

### 备份和恢复

```bash
# 备份公共数据
tar -czf shared_data_backup.tar.gz data/shared/

# 恢复
tar -xzf shared_data_backup.tar.gz
```

## 🐛 故障排查

### 问题：文件无法访问

检查文件权限：
```bash
ls -la data/shared/CFFEX/IF/trade_tick/
```

### 问题：API 返回空列表

检查数据库：
```bash
cd nautilus_ui/backend
uv run python -c "
from app.database import async_session_maker
from app.models import SharedDataset
from sqlalchemy import select
import asyncio

async def check():
    async with async_session_maker() as session:
        result = await session.execute(select(SharedDataset))
        datasets = result.scalars().all()
        print(f'数据集数量: {len(datasets)}')

asyncio.run(check())
"
```

## 📚 相关文档

- [添加新数据集指南](./ADDING_SHARED_DATASETS.md) - 详细步骤
- [共享数据目录结构](./SHARED_DATA_STRUCTURE.md) - 架构设计
- [NautilusTrader 文档](https://nautilustrader.io/docs/) - ParquetDataCatalog 使用

## ✅ 完成状态

- [x] 数据库模型（Instrument, SharedDataset）
- [x] 数据库迁移（添加 is_public, symbol, catalog_path）
- [x] 目录重组（按 venue/symbol/data_type 组织）
- [x] 公共 API 端点
- [x] 数据初始化脚本
- [x] 添加新数据集脚本
- [x] 文档和示例
- [ ] 前端 UI（计划中）
- [ ] 数据验证（计划中）
- [ ] 缓存优化（计划中）
