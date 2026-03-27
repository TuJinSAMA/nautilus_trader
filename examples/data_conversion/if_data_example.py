#!/usr/bin/env python3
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
IF期货数据转换示例

演示如何将IF期货CSV/ZIP数据转换为Parquet格式并加载到NautilusTrader。

支持两种输入格式：
1. CSV文件
2. ZIP压缩文件（无需解压，直接从zip中读取CSV）

步骤：
1. 转换CSV/ZIP → Parquet（只需执行一次）
2. 创建合约对象
3. 加载QuoteTick数据
4. 用于回测

用法:
    # 转换单个ZIP文件
    python if_data_example.py convert --input ./data/IF/20110331.zip --output ./data_parquet

    # 批量转换目录
    python if_data_example.py convert --input ./data/IF --output ./data_parquet --batch

    # 加载数据
    python if_data_example.py load --symbol IF1104 --cache-dir ./data_parquet
"""

import argparse
from pathlib import Path

from examples.data_conversion.if_data_converter import (
    convert_directory,
    convert_if_csv_to_parquet,
    convert_if_zip_to_parquet,
)
from examples.data_conversion.if_data_loader import IFDataLoader


def convert_data(input_path: str, output_path: str | None = None, batch: bool = False) -> None:
    """
    转换CSV/ZIP数据为Parquet格式

    Parameters
    ----------
    input_path : str
        输入文件或目录
    output_path : str | None
        输出目录（可选）
    batch : bool
        是否批量处理
    """
    input_path = Path(input_path)

    if batch:
        print(f"批量转换目录: {input_path}")
        convert_directory(
            input_dir=input_path,
            output_dir=output_path,
            compression="zstd",
            compression_level=9,
        )
    elif input_path.suffix == ".zip":
        print(f"转换ZIP文件: {input_path}")
        output_dir = Path(output_path) if output_path else input_path.parent / "parquet"
        convert_if_zip_to_parquet(
            zip_path=input_path,
            output_dir=output_dir,
            compression="zstd",
            compression_level=9,
        )
    else:
        print(f"转换CSV文件: {input_path}")
        convert_if_csv_to_parquet(
            input_path=input_path,
            output_path=output_path,
            compression="zstd",
            compression_level=9,
        )


def load_data(symbol: str, cache_dir: str) -> None:
    """
    加载Parquet数据并显示信息

    Parameters
    ----------
    symbol : str
        合约代码
    cache_dir : str
        数据缓存目录
    """
    loader = IFDataLoader(cache_dir=cache_dir)

    instrument = loader.get_instrument(symbol)
    print(f"\n合约信息:")
    print(f"  合约ID: {instrument.id}")
    print(f"  标的: {instrument.underlying}")
    print(f"  交易所: {instrument.exchange}")
    print(f"  货币: {instrument.currency}")
    print(f"  合约乘数: {instrument.multiplier}")
    print(f"  价格精度: {instrument.price_precision}")
    print(f"  最小变动价位: {instrument.price_increment}")

    quotes = loader.load_quotes(symbol)
    print(f"\n数据统计:")
    print(f"  QuoteTick 数量: {len(quotes)}")

    if quotes:
        from datetime import datetime

        first_ts = quotes[0].ts_event
        last_ts = quotes[-1].ts_event

        first_dt = datetime.utcfromtimestamp(first_ts / 1_000_000_000)
        last_dt = datetime.utcfromtimestamp(last_ts / 1_000_000_000)

        print(f"  时间范围: {first_dt} ~ {last_dt}")
        print(
            f"  买一价范围: {min(q.bid_price for q in quotes)} ~ {max(q.bid_price for q in quotes)}"
        )
        print(
            f"  卖一价范围: {min(q.ask_price for q in quotes)} ~ {max(q.ask_price for q in quotes)}"
        )


def main():
    parser = argparse.ArgumentParser(description="IF期货数据转换示例")

    subparsers = parser.add_subparsers(dest="command", help="可用命令")

    # convert 命令
    convert_parser = subparsers.add_parser("convert", help="转换CSV/ZIP到Parquet")
    convert_parser.add_argument("--input", "-i", required=True, help="输入文件或目录路径")
    convert_parser.add_argument("--output", "-o", help="输出目录（可选）")
    convert_parser.add_argument("--batch", "-b", action="store_true", help="批量处理目录")

    # load 命令
    load_parser = subparsers.add_parser("load", help="加载Parquet数据")
    load_parser.add_argument("--symbol", "-s", required=True, help="合约代码")
    load_parser.add_argument("--cache-dir", "-c", default="./data_parquet", help="数据缓存目录")

    args = parser.parse_args()

    if args.command == "convert":
        convert_data(args.input, args.output, args.batch)
    elif args.command == "load":
        load_data(args.symbol, args.cache_dir)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
