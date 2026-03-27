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
IF期货回测运行脚本

运行最小化 BuyAndHold 策略来验证数据加载和回测引擎是否正常工作。

用法:
    # 使用单日数据测试
    python -m examples.data_conversion.run_backtest --date 2011-04-06 --symbol IF1104

    # 使用完整数据（所有日期）
    python -m examples.data_conversion.run_backtest --symbol IF1104 --all-dates
"""

from __future__ import annotations

import argparse
from decimal import Decimal
from pathlib import Path

from nautilus_trader.backtest.engine import BacktestEngine
from nautilus_trader.config import BacktestEngineConfig
from nautilus_trader.config import LoggingConfig
from nautilus_trader.model.currencies import CNY
from nautilus_trader.model.enums import AccountType, BookType, OmsType
from nautilus_trader.model.identifiers import InstrumentId, TraderId, Venue
from nautilus_trader.model.objects import Money

from examples.data_conversion.if_data_loader import create_if_instrument
from examples.data_conversion.strategies.buy_and_hold import (
    BuyAndHold,
    BuyAndHoldConfig,
)


def run_backtest(
    cache_dir: str | Path,
    symbol: str,
    date: str | None = None,
    starting_balance: Decimal = Decimal("1000000"),
    log_level: str = "INFO",
    output_report: str | None = None,
) -> None:
    """
    运行回测

    Parameters
    ----------
    cache_dir : str | Path
        Parquet 数据目录
    symbol : str
        合约代码（如 IF1104）
    date : str | None
        单日测试日期（格式：YYYY-MM-DD），None 表示加载所有数据
    starting_balance : Decimal
        初始资金
    log_level : str
        日志级别
    output_report : str | None
        HTML 报告输出路径，None 表示不生成报告
    """
    cache_dir = Path(cache_dir)

    print("=" * 60)
    print("IF期货回测 - BuyAndHold策略")
    print("=" * 60)

    config = BacktestEngineConfig(
        trader_id=TraderId("IF-BACKTEST-001"),
        logging=LoggingConfig(log_level=log_level),
    )
    engine = BacktestEngine(config=config)

    venue = Venue("CFFEX")
    engine.add_venue(
        venue=venue,
        oms_type=OmsType.NETTING,
        book_type=BookType.L1_MBP,
        account_type=AccountType.MARGIN,
        base_currency=CNY,
        starting_balances=[Money(starting_balance, CNY)],
    )

    instrument = create_if_instrument(symbol)
    engine.add_instrument(instrument)

    print(f"\n正在加载数据: {symbol}" + (f" 日期: {date}" if date else ""))

    quotes = _load_quotes(cache_dir, symbol, date)

    if not quotes:
        print("错误: 未找到数据")
        return

    print(f"已加载 {len(quotes)} 条 QuoteTick")

    if quotes:
        from datetime import datetime

        first_ts = quotes[0].ts_event
        last_ts = quotes[-1].ts_event
        first_dt = datetime.utcfromtimestamp(first_ts / 1_000_000_000)
        last_dt = datetime.utcfromtimestamp(last_ts / 1_000_000_000)
        print(f"时间范围: {first_dt} ~ {last_dt}")

    engine.add_data(quotes)

    instrument_id = InstrumentId.from_str(f"{symbol}.CFFEX")
    strategy_config = BuyAndHoldConfig(
        instrument_id=instrument_id,
        trade_size=Decimal("1"),
    )

    strategy = BuyAndHold(strategy_config)
    engine.add_strategy(strategy)

    print("\n开始回测...")
    engine.run()

    print("\n" + "=" * 60)
    print("回测完成")
    print("=" * 60)

    _print_results(engine, venue)

    if output_report:
        print("\n生成 HTML 报告...")
        try:
            from nautilus_trader.analysis.tearsheet import create_tearsheet

            create_tearsheet(
                engine=engine,
                output_path=output_report,
                title=f"IF期货回测报告 - {symbol}",
            )
            print(f"HTML 报告已保存: {output_report}")
        except ImportError:
            print("警告: 需要 plotly 库来生成报告")
            print("安装命令: pip install plotly")


def _load_quotes(cache_dir: Path, symbol: str, date: str | None = None):
    """
    从 Parquet 文件加载 QuoteTick 数据

    Parameters
    ----------
    cache_dir : Path
        数据目录
    symbol : str
        合约代码
    date : str | None
        可选日期筛选

    Returns
    -------
    list[QuoteTick]
    """
    import pandas as pd

    from nautilus_trader.model.data import QuoteTick

    instrument = create_if_instrument(symbol)

    quotes: list[QuoteTick] = []

    if date:
        date_str = date.replace("-", "")
        pattern = f"{date_str}_{symbol}.parquet"
        files = list(cache_dir.glob(pattern))
    else:
        pattern = f"*_{symbol}.parquet"
        files = list(cache_dir.glob(pattern))

    if not files:
        files = list(cache_dir.glob(f"*{symbol}.parquet"))

    print(f"找到 {len(files)} 个数据文件")

    for pq_file in sorted(files):
        df = pd.read_parquet(pq_file)
        df = df[df["instrument_id"] == symbol]

        for _, row in df.iterrows():
            try:
                bid_price = instrument.make_price(row["bid_price"])
                ask_price = instrument.make_price(row["ask_price"])
                bid_size = instrument.make_qty(row["bid_size"])
                ask_size = instrument.make_qty(row["ask_size"])

                quote = QuoteTick(
                    instrument_id=instrument.id,
                    bid_price=bid_price,
                    ask_price=ask_price,
                    bid_size=bid_size,
                    ask_size=ask_size,
                    ts_event=row["ts_event"],
                    ts_init=row["ts_event"],
                )
                quotes.append(quote)
            except Exception:
                continue

    quotes.sort(key=lambda x: x.ts_event)

    return quotes


def _print_results(engine: BacktestEngine, venue: Venue) -> None:
    """打印回测结果"""
    print("\n账户报告:")
    print("-" * 60)
    try:
        report = engine.trader.generate_account_report(venue)
        print(report)
    except Exception as e:
        print(f"无法生成账户报告: {e}")

    print("\n持仓报告:")
    print("-" * 60)
    try:
        report = engine.trader.generate_positions_report()
        print(report)
    except Exception as e:
        print(f"无法生成持仓报告: {e}")

    print("\n订单统计:")
    print("-" * 60)
    orders = engine.cache.orders()
    print(f"总订单数: {len(orders)}")

    from nautilus_trader.model.enums import OrderStatus

    filled_orders = [o for o in orders if o.status == OrderStatus.FILLED]
    rejected_orders = [o for o in orders if o.status == OrderStatus.REJECTED]
    print(f"已成交订单: {len(filled_orders)}")
    print(f"被拒绝订单: {len(rejected_orders)}")

    if rejected_orders:
        print("\n被拒绝订单详情:")
        for order in rejected_orders:
            print(f"  {order.client_order_id}: {order.status}")


def main():
    parser = argparse.ArgumentParser(
        description="IF期货回测 - BuyAndHold策略",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
    # 使用单日数据测试（推荐首次测试）
    python -m examples.data_conversion.run_backtest --date 2011-04-06 --symbol IF1104

    # 使用所有可用数据
    python -m examples.data_conversion.run_backtest --symbol IF1104 --all-dates
        """,
    )

    parser.add_argument(
        "--cache-dir",
        "-c",
        type=str,
        default="./data/parquet",
        help="Parquet 数据目录 (默认: ./data/parquet)",
    )
    parser.add_argument(
        "--symbol",
        "-s",
        type=str,
        default="IF1104",
        help="合约代码 (默认: IF1104)",
    )
    parser.add_argument(
        "--date",
        "-d",
        type=str,
        default=None,
        help="单日测试日期，格式 YYYY-MM-DD (默认: 2011-04-06)",
    )
    parser.add_argument(
        "--all-dates",
        "-a",
        action="store_true",
        help="加载所有可用日期的数据",
    )
    parser.add_argument(
        "--balance",
        "-b",
        type=float,
        default=1000000,
        help="初始资金 (默认: 1000000)",
    )
    parser.add_argument(
        "--log-level",
        "-l",
        type=str,
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="日志级别 (默认: INFO)",
    )
    parser.add_argument(
        "--report",
        "-r",
        type=str,
        default=None,
        help="HTML 报告输出路径 (例如: backtest_report.html)",
    )

    args = parser.parse_args()

    if args.date is None and not args.all_dates:
        args.date = "2011-04-06"

    run_backtest(
        cache_dir=args.cache_dir,
        symbol=args.symbol,
        date=args.date,
        starting_balance=Decimal(str(args.balance)),
        log_level=args.log_level,
        output_report=args.report,
    )


if __name__ == "__main__":
    main()
