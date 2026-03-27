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
IF期货主力合约识别模块

识别每个交易日的主力合约（成交量最大的合约）。
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pandas as pd


def get_main_contracts(
    cache_dir: str | Path,
    start_date: str,
    end_date: str,
    cache_file: str | Path | None = None,
) -> dict[str, str]:
    """
    获取指定日期范围内的主力合约映射。

    Parameters
    ----------
    cache_dir : str | Path
        Parquet 数据目录
    start_date : str
        开始日期，格式 YYYY-MM-DD
    end_date : str
        结束日期，格式 YYYY-MM-DD
    cache_file : str | Path | None
        缓存文件路径，如果存在则直接加载，否则生成后保存

    Returns
    -------
    dict[str, str]
        {日期: 主力合约} 映射，日期格式为 YYYY-MM-DD
    """
    cache_dir = Path(cache_dir)

    if cache_file:
        cache_file = Path(cache_file)
        if cache_file.exists():
            with open(cache_file, "r") as f:
                return json.load(f)

    start_dt = datetime.strptime(start_date, "%Y-%m-%d")
    end_dt = datetime.strptime(end_date, "%Y-%m-%d")

    all_files = sorted(cache_dir.glob("*_IF*.parquet"))

    date_contract_volumes: dict[str, dict[str, float]] = {}

    for pq_file in all_files:
        filename = pq_file.stem
        parts = filename.split("_")
        if len(parts) != 2:
            continue

        date_str_raw = parts[0]
        contract = parts[1]

        try:
            file_date = datetime.strptime(date_str_raw, "%Y%m%d")
        except ValueError:
            continue

        if file_date < start_dt or file_date > end_dt:
            continue

        date_str = file_date.strftime("%Y-%m-%d")

        try:
            df = pd.read_parquet(pq_file)
            total_volume = df["volume"].sum()

            if date_str not in date_contract_volumes:
                date_contract_volumes[date_str] = {}

            date_contract_volumes[date_str][contract] = total_volume
        except Exception as e:
            print(f"警告: 读取文件 {pq_file} 失败: {e}")
            continue

    main_contracts = {}
    for date_str, contract_volumes in sorted(date_contract_volumes.items()):
        if contract_volumes:
            main_contract = max(contract_volumes, key=contract_volumes.get)
            main_contracts[date_str] = main_contract

    if cache_file:
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        with open(cache_file, "w") as f:
            json.dump(main_contracts, f, indent=2, ensure_ascii=False)
        print(f"主力合约映射已保存到: {cache_file}")

    return main_contracts


def get_contracts_by_date(
    cache_dir: str | Path,
    date: str,
) -> list[str]:
    """
    获取指定日期的所有可用合约。

    Parameters
    ----------
    cache_dir : str | Path
        Parquet 数据目录
    date : str
        日期，格式 YYYY-MM-DD 或 YYYYMMDD

    Returns
    -------
    list[str]
        合约代码列表
    """
    cache_dir = Path(cache_dir)

    if "-" in date:
        date_str = date.replace("-", "")
    else:
        date_str = date

    files = list(cache_dir.glob(f"{date_str}_IF*.parquet"))
    contracts = []
    for f in files:
        parts = f.stem.split("_")
        if len(parts) == 2:
            contracts.append(parts[1])

    return sorted(contracts)


def get_trading_dates(
    cache_dir: str | Path,
    start_date: str | None = None,
    end_date: str | None = None,
) -> list[str]:
    """
    获取所有交易日列表。

    Parameters
    ----------
    cache_dir : str | Path
        Parquet 数据目录
    start_date : str | None
        开始日期（可选）
    end_date : str | None
        结束日期（可选）

    Returns
    -------
    list[str]
        交易日列表，格式 YYYY-MM-DD
    """
    cache_dir = Path(cache_dir)

    start_dt = datetime.strptime(start_date, "%Y-%m-%d") if start_date else None
    end_dt = datetime.strptime(end_date, "%Y-%m-%d") if end_date else None

    all_files = sorted(cache_dir.glob("*_IF*.parquet"))

    dates = set()
    for pq_file in all_files:
        filename = pq_file.stem
        parts = filename.split("_")
        if len(parts) != 2:
            continue

        date_str_raw = parts[0]
        try:
            file_date = datetime.strptime(date_str_raw, "%Y%m%d")
        except ValueError:
            continue

        if start_dt and file_date < start_dt:
            continue
        if end_dt and file_date > end_dt:
            continue

        dates.add(file_date.strftime("%Y-%m-%d"))

    return sorted(dates)


def print_main_contracts_summary(main_contracts: dict[str, str]) -> None:
    """
    打印主力合约切换摘要。

    Parameters
    ----------
    main_contracts : dict[str, str]
        主力合约映射
    """
    print("\n主力合约切换时间线:")
    print("-" * 50)

    prev_contract = None
    start_date = None

    for date_str, contract in sorted(main_contracts.items()):
        if prev_contract is None:
            start_date = date_str
            prev_contract = contract
        elif contract != prev_contract:
            print(f"{start_date} ~ {date_str}: {prev_contract}")
            start_date = date_str
            prev_contract = contract

    if prev_contract and start_date:
        last_date = max(main_contracts.keys())
        print(f"{start_date} ~ {last_date}: {prev_contract}")

    print("-" * 50)

    unique_contracts = sorted(set(main_contracts.values()))
    print(f"总计 {len(unique_contracts)} 个合约: {', '.join(unique_contracts)}")


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="IF期货主力合约识别")
    parser.add_argument(
        "--cache-dir",
        "-c",
        type=str,
        default="./examples/data_conversion/data/parquet",
        help="Parquet 数据目录",
    )
    parser.add_argument(
        "--start-date",
        "-s",
        type=str,
        default="2019-01-01",
        help="开始日期",
    )
    parser.add_argument(
        "--end-date",
        "-e",
        type=str,
        default="2023-12-31",
        help="结束日期",
    )
    parser.add_argument(
        "--output",
        "-o",
        type=str,
        default=None,
        help="输出JSON文件路径",
    )

    args = parser.parse_args()

    output_file = args.output or f"main_contracts_{args.start_date[:7]}_{args.end_date[:7]}.json"

    main_contracts = get_main_contracts(
        cache_dir=args.cache_dir,
        start_date=args.start_date,
        end_date=args.end_date,
        cache_file=output_file,
    )

    print_main_contracts_summary(main_contracts)

    print(f"\n共 {len(main_contracts)} 个交易日")
    print(f"主力合约映射已保存到: {output_file}")
