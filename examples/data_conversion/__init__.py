# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2015-2026 Nautech Systems Pty Ltd. All rights reserved.
#  https://nautechsystems.io
#
#  Licensed under the GNU Lesser General Public License Version 3.0 (the "License");
#  You may not use this file except in compliance with the License.
#  You may obtain a copy of the License at https://www.gnu.org/licenses/lgpl-3.0.en.html
#
#  Unless required by applicable law or agreed to in writing, software
#  distributed under the License is distributed on an "AS IS" BASIS,
#  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
#  See the License for the specific language governing permissions and
#  limitations under the License.
# -------------------------------------------------------------------------------------------------
"""
IF期货数据转换和加载工具

用于将中国金融期货交易所(CFFEX)的IF期货tick数据转换为NautilusTrader可用的格式。

支持两种输入格式：
1. CSV文件
2. ZIP压缩文件（无需解压，直接从zip中读取CSV）

示例:
    # 从ZIP转换CSV到Parquet（无需解压）
    python -m examples.data_conversion.if_data_converter --input ./data/IF --batch

    # 加载数据到回测引擎
    from examples.data_conversion.if_data_loader import IFDataLoader
    loader = IFDataLoader(cache_dir="./data_parquet")
    quotes = loader.load_quotes("IF1104")
"""

from examples.data_conversion.if_data_converter import (
    convert_directory,
    convert_if_csv_to_parquet,
    convert_if_zip_to_parquet,
    parse_if_csv,
    parse_if_csv_from_zip,
)
from examples.data_conversion.if_data_loader import (
    IFBacktestRunner,
    IFDataLoader,
    create_if_instrument,
)
from examples.data_conversion.strategies.buy_and_hold import (
    BuyAndHold,
    BuyAndHoldConfig,
)

__all__ = [
    "parse_if_csv",
    "parse_if_csv_from_zip",
    "convert_if_csv_to_parquet",
    "convert_if_zip_to_parquet",
    "convert_directory",
    "create_if_instrument",
    "IFDataLoader",
    "IFBacktestRunner",
    "BuyAndHold",
    "BuyAndHoldConfig",
]
