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
IF期货（沪深300股指期货）数据转换器

将中国金融期货交易所(CFFEX)的IF期货tick数据从CSV格式转换为Parquet格式，
以便用于NautilusTrader回测。

支持两种输入格式：
1. CSV文件
2. ZIP压缩文件（无需解压，直接从zip中读取CSV）

CSV数据格式：
- TradingDay: 日期 YYYYMMDD
- InstrumentID: 合约代码如 IF2603
- UpdateTime: 时间 HH:MM:SS
- UpdateMillisec: 毫秒
- LastPrice: 最新价
- Volume: 累计成交量
- BidPrice1: 买一价
- BidVolume1: 买一量
- AskPrice1: 卖一价
- AskVolume1: 卖一量
- AveragePrice: 均价
- Turnover: 累计成交额
- OpenInterest: 持仓量

用法:
    # 转换单个CSV文件
    python if_data_converter.py --input ./data/IF2603.csv --output ./output/IF2603.parquet

    # 转换单个ZIP文件（自动处理zip内的所有CSV）
    python if_data_converter.py --input ./data/20110331.zip --output ./output/

    # 批量转换目录（自动识别CSV和ZIP）
    python if_data_converter.py --input ./data/IF --output ./data_parquet --batch
"""

import argparse
import zipfile
from datetime import datetime
from io import StringIO
from pathlib import Path
from typing import Any

import pandas as pd


def _parse_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    """
    解析IF期货CSV数据框（内部函数）

    Parameters
    ----------
    df : pd.DataFrame
        原始CSV数据框

    Returns
    -------
    pd.DataFrame
        解析后的数据框
    """
    expected_columns = {
        "TradingDay": "trading_day",
        "InstrumentID": "instrument_id",
        "UpdateTime": "update_time",
        "UpdateMillisec": "update_millisec",
        "LastPrice": "last_price",
        "Volume": "volume",
        "BidPrice1": "bid_price",
        "BidVolume1": "bid_size",
        "AskPrice1": "ask_price",
        "AskVolume1": "ask_size",
        "AveragePrice": "average_price",
        "Turnover": "turnover",
        "OpenInterest": "open_interest",
    }

    df = df.rename(columns=expected_columns)

    df["date_str"] = df["trading_day"].astype(str)
    df["time_str"] = df["update_time"].astype(str)

    def parse_datetime(row: pd.Series) -> datetime | None:
        try:
            date_str = row["date_str"]
            time_str = row["time_str"]
            millisec = int(row["update_millisec"]) if pd.notna(row["update_millisec"]) else 0

            year = int(date_str[:4])
            month = int(date_str[4:6])
            day = int(date_str[6:8])

            time_parts = time_str.split(":")
            hour = int(time_parts[0])
            minute = int(time_parts[1])
            second = int(time_parts[2])

            return datetime(year, month, day, hour, minute, second, millisec * 1000)
        except (ValueError, IndexError):
            return None

    df["datetime"] = df.apply(parse_datetime, axis=1)
    df = df.dropna(subset=["datetime"])
    df["ts_event"] = df["datetime"].apply(lambda x: int(x.timestamp() * 1_000_000_000) if x else 0)
    df = df.dropna(subset=["bid_price", "ask_price"])

    columns_to_keep = [
        "instrument_id",
        "ts_event",
        "bid_price",
        "ask_price",
        "bid_size",
        "ask_size",
        "last_price",
        "volume",
        "turnover",
        "open_interest",
    ]
    df = df[[col for col in columns_to_keep if col in df.columns]]
    df = df.sort_values("ts_event").reset_index(drop=True)

    return df


def parse_if_csv(filepath: str | Path) -> pd.DataFrame:
    """
    解析IF期货CSV文件

    Parameters
    ----------
    filepath : str | Path
        CSV文件路径

    Returns
    -------
    pd.DataFrame
        解析后的数据框
    """
    df = pd.read_csv(filepath)
    return _parse_dataframe(df)


def parse_if_csv_from_zip(
    zip_path: str | Path,
    csv_pattern: str = "*.csv",
) -> dict[str, pd.DataFrame]:
    """
    直接从ZIP文件中解析CSV（无需解压到磁盘）

    Parameters
    ----------
    zip_path : str | Path
        ZIP文件路径
    csv_pattern : str
        ZIP内CSV文件的匹配模式，默认 "*.csv"

    Returns
    -------
    dict[str, pd.DataFrame]
        文件名到数据框的映射
    """
    zip_path = Path(zip_path)
    results = {}

    with zipfile.ZipFile(zip_path, "r") as zf:
        csv_files = [f for f in zf.namelist() if f.endswith(".csv")]

        for csv_file in csv_files:
            with zf.open(csv_file) as f:
                df = pd.read_csv(f)
                results[csv_file] = _parse_dataframe(df)

    return results


def convert_to_parquet(
    df: pd.DataFrame,
    output_path: str | Path,
    compression: str = "zstd",
    compression_level: int = 9,
) -> dict[str, Any]:
    """
    将DataFrame保存为Parquet格式

    Parameters
    ----------
    df : pd.DataFrame
        数据框
    output_path : str | Path
        输出文件路径
    compression : str
        压缩算法：'snappy', 'gzip', 'zstd'（默认，压缩比最高）
    compression_level : int
        压缩级别（zstd: 1-22，默认9）

    Returns
    -------
    dict[str, Any]
        包含文件大小和压缩比的信息
    """
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    if compression == "zstd":
        df.to_parquet(
            output_path,
            compression=compression,
            compression_level=compression_level,
            index=False,
        )
    else:
        df.to_parquet(
            output_path,
            compression=compression,
            index=False,
        )

    file_size = output_path.stat().st_size
    row_count = len(df)

    return {
        "output_path": str(output_path),
        "file_size_mb": file_size / (1024 * 1024),
        "row_count": row_count,
    }


def convert_if_csv_to_parquet(
    input_path: str | Path,
    output_path: str | Path | None = None,
    compression: str = "zstd",
    compression_level: int = 9,
    verbose: bool = True,
) -> dict[str, Any]:
    """
    将IF期货CSV文件转换为Parquet格式

    Parameters
    ----------
    input_path : str | Path
        输入CSV文件路径
    output_path : str | Path | None
        输出Parquet文件路径（默认：同目录下同名.parquet）
    compression : str
        压缩算法
    compression_level : int
        压缩级别
    verbose : bool
        是否打印详细信息

    Returns
    -------
    dict[str, Any]
        转换结果信息
    """
    input_path = Path(input_path)

    if output_path is None:
        output_path = input_path.with_suffix(".parquet")
    else:
        output_path = Path(output_path)

    if verbose:
        print(f"读取CSV: {input_path}")

    original_size = input_path.stat().st_size / (1024 * 1024)

    df = parse_if_csv(input_path)

    if verbose:
        print(f"  解析行数: {len(df)}")
        if len(df) > 0:
            print(f"  时间范围: {df['ts_event'].min()} - {df['ts_event'].max()}")

    result = convert_to_parquet(df, output_path, compression, compression_level)

    compressed_size = result["file_size_mb"]
    ratio = original_size / compressed_size if compressed_size > 0 else 0

    if verbose:
        print(f"  原始大小: {original_size:.2f} MB")
        print(f"  压缩大小: {compressed_size:.2f} MB")
        print(f"  压缩比: {ratio:.1f}x")
        print(f"  输出文件: {output_path}")

    return {
        **result,
        "original_size_mb": original_size,
        "compression_ratio": ratio,
    }


def convert_if_zip_to_parquet(
    zip_path: str | Path,
    output_dir: str | Path,
    compression: str = "zstd",
    compression_level: int = 9,
    verbose: bool = True,
    use_date_prefix: bool = True,
) -> list[dict[str, Any]]:
    """
    将ZIP文件中的CSV直接转换为Parquet格式（无需解压）

    Parameters
    ----------
    zip_path : str | Path
        输入ZIP文件路径
    output_dir : str | Path
        输出目录
    compression : str
        压缩算法
    compression_level : int
        压缩级别
    verbose : bool
        是否打印详细信息
    use_date_prefix : bool
        是否在文件名前加上日期前缀（避免不同日期的同名合约数据覆盖）

    Returns
    -------
    list[dict[str, Any]]
        所有文件的转换结果
    """
    zip_path = Path(zip_path)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    date_prefix = zip_path.stem if use_date_prefix else ""

    if verbose:
        print(f"读取ZIP: {zip_path}")

    original_size = zip_path.stat().st_size / (1024 * 1024)

    dfs = parse_if_csv_from_zip(zip_path)

    results = []

    for csv_name, df in dfs.items():
        csv_basename = Path(csv_name).stem

        if use_date_prefix and date_prefix:
            output_filename = f"{date_prefix}_{csv_basename}.parquet"
        else:
            output_filename = f"{csv_basename}.parquet"

        output_path = output_dir / output_filename

        if verbose:
            print(f"  处理: {csv_name}")
            print(f"  解析行数: {len(df)}")

        if len(df) == 0:
            if verbose:
                print(f"  跳过（无有效数据）")
            continue

        result = convert_to_parquet(df, output_path, compression, compression_level)
        results.append(result)

        if verbose:
            print(f"  输出: {output_path} ({result['file_size_mb']:.2f} MB)")

    if verbose:
        total_compressed = sum(r["file_size_mb"] for r in results)
        ratio = original_size / total_compressed if total_compressed > 0 else 0
        print(f"  ZIP大小: {original_size:.2f} MB")
        print(f"  总输出: {total_compressed:.2f} MB")
        print(f"  压缩比: {ratio:.1f}x")

    return results


def convert_directory(
    input_dir: str | Path,
    output_dir: str | Path | None = None,
    pattern: str = "*",
    compression: str = "zstd",
    compression_level: int = 9,
    verbose: bool = True,
) -> list[dict[str, Any]]:
    """
    批量转换目录下的所有CSV和ZIP文件

    Parameters
    ----------
    input_dir : str | Path
        输入目录
    output_dir : str | Path | None
        输出目录（默认：输入目录下的parquet子目录）
    pattern : str
        文件匹配模式（自动识别.csv和.zip）
    compression : str
        压缩算法
    compression_level : int
        压缩级别
    verbose : bool
        是否打印详细信息

    Returns
    -------
    list[dict[str, Any]]
        所有文件的转换结果
    """
    input_dir = Path(input_dir)

    if output_dir is None:
        output_dir = input_dir / "parquet"
    else:
        output_dir = Path(output_dir)

    output_dir.mkdir(parents=True, exist_ok=True)

    csv_files = list(input_dir.glob(pattern if pattern.endswith(".csv") else f"{pattern}.csv"))
    csv_files = (
        [f for f in input_dir.glob(f"{pattern}.csv") if f.is_file()]
        if pattern == "*"
        else list(input_dir.glob(pattern))
    )
    csv_files = (
        [f for f in input_dir.glob("*.csv") if f.is_file()]
        if pattern == "*"
        else list(input_dir.glob(pattern))
    )

    zip_files = (
        [f for f in input_dir.glob("*.zip") if f.is_file()]
        if pattern == "*"
        else list(input_dir.glob(pattern))
    )
    zip_files = [f for f in zip_files if f.suffix == ".zip"]
    csv_files = [f for f in csv_files if f.suffix == ".csv"]

    if verbose:
        print(f"发现 {len(csv_files)} 个CSV文件, {len(zip_files)} 个ZIP文件")
        print(f"输出目录: {output_dir}")
        print("-" * 50)

    results = []

    total_original_size = 0.0

    for csv_file in csv_files:
        output_file = output_dir / f"{csv_file.stem}.parquet"
        result = convert_if_csv_to_parquet(
            csv_file,
            output_file,
            compression,
            compression_level,
            verbose,
        )
        results.append(result)
        total_original_size += result.get("original_size_mb", 0)
        if verbose:
            print()

    for zip_file in zip_files:
        zip_original_size = zip_file.stat().st_size / (1024 * 1024)
        zip_results = convert_if_zip_to_parquet(
            zip_file,
            output_dir,
            compression,
            compression_level,
            verbose,
        )
        for r in zip_results:
            r["original_size_mb"] = zip_original_size / len(zip_results) if zip_results else 0
        results.extend(zip_results)
        total_original_size += zip_original_size
        if verbose:
            print()

    if verbose:
        total_compressed = sum(r["file_size_mb"] for r in results)
        total_ratio = total_original_size / total_compressed if total_compressed > 0 else 0

        print("=" * 50)
        print(f"总计:")
        print(f"  文件数量: {len(results)}")
        print(f"  原始大小: {total_original_size:.2f} MB")
        print(f"  压缩大小: {total_compressed:.2f} MB")
        print(f"  总压缩比: {total_ratio:.1f}x")

    return results


def main():
    parser = argparse.ArgumentParser(
        description="IF期货数据转换器：CSV/ZIP → Parquet",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  # 转换单个CSV文件
  python if_data_converter.py --input ./data/IF2603.csv --output ./output/IF2603.parquet

  # 转换单个ZIP文件（自动处理zip内的所有CSV）
  python if_data_converter.py --input ./data/20110331.zip --output ./output/

  # 批量转换目录（自动识别CSV和ZIP）
  python if_data_converter.py --input ./data/IF --output ./data_parquet --batch

  # 只转换ZIP文件
  python if_data_converter.py --input ./data/IF --output ./data_parquet --batch --pattern "*.zip"
        """,
    )

    parser.add_argument(
        "--input",
        "-i",
        type=str,
        required=True,
        help="输入CSV/ZIP文件或目录路径",
    )

    parser.add_argument(
        "--output",
        "-o",
        type=str,
        help="输出Parquet文件或目录路径（默认：同目录）",
    )

    parser.add_argument(
        "--batch",
        "-b",
        action="store_true",
        help="批量模式：转换目录下所有CSV和ZIP文件",
    )

    parser.add_argument(
        "--pattern",
        "-p",
        type=str,
        default="*",
        help="批量模式下的文件匹配模式（默认：*，即所有CSV和ZIP）",
    )

    parser.add_argument(
        "--compression",
        "-c",
        type=str,
        choices=["snappy", "gzip", "zstd"],
        default="zstd",
        help="压缩算法（默认：zstd，压缩比最高）",
    )

    parser.add_argument(
        "--compression-level",
        "-l",
        type=int,
        default=9,
        help="压缩级别（zstd: 1-22，默认：9）",
    )

    parser.add_argument(
        "--quiet",
        "-q",
        action="store_true",
        help="安静模式：不打印详细信息",
    )

    args = parser.parse_args()

    verbose = not args.quiet
    input_path = Path(args.input)

    if args.batch:
        convert_directory(
            input_dir=args.input,
            output_dir=args.output,
            pattern=args.pattern,
            compression=args.compression,
            compression_level=args.compression_level,
            verbose=verbose,
        )
    elif input_path.suffix == ".zip":
        output_dir = Path(args.output) if args.output else input_path.parent / "parquet"
        convert_if_zip_to_parquet(
            zip_path=args.input,
            output_dir=output_dir,
            compression=args.compression,
            compression_level=args.compression_level,
            verbose=verbose,
        )
    else:
        convert_if_csv_to_parquet(
            input_path=args.input,
            output_path=args.output,
            compression=args.compression,
            compression_level=args.compression_level,
            verbose=verbose,
        )


if __name__ == "__main__":
    main()
