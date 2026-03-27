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
IF期货回测运行脚本 - 支持主力合约自动切换

自动跟踪主力合约，在合约换月时自动平仓并切换到新主力合约继续交易。

用法:
    python -m examples.data_conversion.run_backtest_rollover \\
        --start-date 2019-01-01 --end-date 2023-12-31 --report backtest.html
"""

from __future__ import annotations

import argparse
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from nautilus_trader.backtest.engine import BacktestEngine
from nautilus_trader.config import BacktestEngineConfig
from nautilus_trader.config import LoggingConfig
from nautilus_trader.model.currencies import CNY
from nautilus_trader.model.data import BarType
from nautilus_trader.model.enums import AccountType
from nautilus_trader.model.enums import BookType
from nautilus_trader.model.enums import OmsType
from nautilus_trader.model.identifiers import InstrumentId
from nautilus_trader.model.identifiers import TraderId
from nautilus_trader.model.identifiers import Venue
from nautilus_trader.model.objects import Money

from examples.data_conversion.if_data_loader import create_if_instrument
from examples.data_conversion.if_main_contract import get_main_contracts
from examples.data_conversion.if_main_contract import get_trading_dates
from examples.data_conversion.strategies.ema_cross_rollover import EMACrossRollover
from examples.data_conversion.strategies.ema_cross_rollover import EMACrossRolloverConfig


def load_quote_ticks(
    cache_dir: Path,
    symbol: str,
    date: str,
    instrument_id: InstrumentId,
):
    """
    从 Parquet 文件加载指定日期的 QuoteTick 数据。

    Parameters
    ----------
    cache_dir : Path
        Parquet 数据目录
    symbol : str
        合约代码
    date : str
        日期，格式 YYYY-MM-DD
    instrument_id : InstrumentId
        合约 ID

    Returns
    -------
    list[QuoteTick]
        QuoteTick 列表
    """
    import pandas as pd

    from nautilus_trader.model.data import QuoteTick

    date_str = date.replace("-", "")
    pattern = f"{date_str}_{symbol}.parquet"
    files = list(cache_dir.glob(pattern))

    if not files:
        return []

    instrument = create_if_instrument(symbol)
    quotes: list[QuoteTick] = []

    for pq_file in files:
        df = pd.read_parquet(pq_file)
        df = df[df["instrument_id"] == symbol]

        for _, row in df.iterrows():
            try:
                bid_price = instrument.make_price(row["bid_price"])
                ask_price = instrument.make_price(row["ask_price"])
                bid_size = instrument.make_qty(row["bid_size"])
                ask_size = instrument.make_qty(row["ask_size"])

                quote = QuoteTick(
                    instrument_id=instrument_id,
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


def run_backtest_with_rollover(
    cache_dir: Path,
    start_date: str,
    end_date: str,
    starting_balance: Decimal = Decimal("1000000"),
    log_level: str = "INFO",
    output_report: str | None = None,
    main_contracts_file: str | None = None,
) -> None:
    """
    运行支持主力合约切换的回测。

    Parameters
    ----------
    cache_dir : Path
        Parquet 数据目录
    start_date : str
        开始日期
    end_date : str
        结束日期
    starting_balance : Decimal
        初始资金
    log_level : str
        日志级别
    output_report : str | None
        HTML 报告路径
    main_contracts_file : str | None
        主力合约映射缓存文件
    """
    print("=" * 70)
    print("IF期货回测 - EMA交叉策略 (支持主力合约切换)")
    print(f"日期范围: {start_date} ~ {end_date}")
    print("=" * 70)

    main_contracts = get_main_contracts(
        cache_dir=cache_dir,
        start_date=start_date,
        end_date=end_date,
        cache_file=main_contracts_file,
    )

    if not main_contracts:
        print("错误: 未找到主力合约数据")
        return

    unique_contracts = sorted(set(main_contracts.values()))
    print(f"\n主力合约切换时间线:")
    prev_contract = None
    start_dt = None
    for date_str, contract in sorted(main_contracts.items()):
        if prev_contract is None:
            start_dt = date_str
            prev_contract = contract
        elif contract != prev_contract:
            print(f"  {start_dt} ~ {date_str}: {prev_contract}")
            start_dt = date_str
            prev_contract = contract
    if prev_contract and start_dt:
        print(f"  {start_dt} ~ {list(main_contracts.keys())[-1]}: {prev_contract}")

    print(f"\n总计 {len(unique_contracts)} 个合约: {', '.join(unique_contracts)}")

    config = BacktestEngineConfig(
        trader_id=TraderId("IF-BACKTEST-ROLLOVER-001"),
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

    instruments_cache: dict[str, object] = {}
    for symbol in unique_contracts:
        instrument = create_if_instrument(symbol)
        engine.add_instrument(instrument)
        instruments_cache[symbol] = instrument

    instrument_ids = [InstrumentId.from_str(f"{symbol}.CFFEX") for symbol in unique_contracts]

    trading_dates = get_trading_dates(cache_dir, start_date, end_date)
    print(f"\n共 {len(trading_dates)} 个交易日")

    total_quotes = 0

    for i, date in enumerate(trading_dates):
        if date not in main_contracts:
            continue

        symbol = main_contracts[date]
        instrument_id = InstrumentId.from_str(f"{symbol}.CFFEX")

        quotes = load_quote_ticks(cache_dir, symbol, date, instrument_id)

        if not quotes:
            continue

        engine.add_data(quotes)
        total_quotes += len(quotes)

        if i % 50 == 0 or i == len(trading_dates) - 1:
            print(
                f"已加载: {date} ({i + 1}/{len(trading_dates)}), "
                f"主力合约: {symbol}, 累计 {total_quotes} 条 QuoteTick"
            )

    print(f"\n总计加载 {total_quotes} 条 QuoteTick")

    if total_quotes == 0:
        print("错误: 未找到数据")
        return

    bar_type = BarType.from_str(f"{unique_contracts[0]}.CFFEX-1-MINUTE-MID-INTERNAL")

    strategy_config = EMACrossRolloverConfig(
        instrument_ids=instrument_ids,
        main_contract_map=main_contracts,
        bar_type=bar_type,
        trade_size=Decimal("1"),
        fast_ema_period=10,
        slow_ema_period=20,
        atr_period=14,
        trailing_atr_multiple=2.0,
    )

    strat = EMACrossRollover(strategy_config)
    engine.add_strategy(strat)

    print("\n开始回测...")
    engine.run()

    print("\n" + "=" * 70)
    print("回测完成")
    print("=" * 70)

    _print_results(engine, venue)

    if output_report:
        _generate_report(engine, output_report, f"IF_Rollover_{start_date}_{end_date}")


def _print_results(engine: BacktestEngine, venue: Venue) -> None:
    """打印回测结果。"""
    print("\n账户报告:")
    print("-" * 70)
    try:
        report = engine.trader.generate_account_report(venue)
        print(report)
    except Exception as e:
        print(f"无法生成账户报告: {e}")

    print("\n持仓报告:")
    print("-" * 70)
    try:
        report = engine.trader.generate_positions_report()
        print(report)
    except Exception as e:
        print(f"无法生成持仓报告: {e}")

    print("\n订单统计:")
    print("-" * 70)
    orders = engine.cache.orders()
    print(f"总订单数: {len(orders)}")

    from nautilus_trader.model.enums import OrderStatus

    filled_orders = [o for o in orders if o.status == OrderStatus.FILLED]
    rejected_orders = [o for o in orders if o.status == OrderStatus.REJECTED]
    print(f"已成交订单: {len(filled_orders)}")
    print(f"被拒绝订单: {len(rejected_orders)}")


def _generate_report(
    engine: BacktestEngine,
    output_path: str,
    title: str,
) -> None:
    """生成 HTML 报告。"""
    print("\n生成 HTML 报告...")
    try:
        from nautilus_trader.analysis.tearsheet import create_tearsheet

        create_tearsheet(
            engine=engine,
            output_path=output_path,
            title=f"IF期货回测报告 - {title}",
        )
        print(f"HTML 报告已保存: {output_path}")
    except ImportError:
        print("警告: 需要 plotly 库来生成报告")
        print("安装命令: pip install plotly")


def main():
    parser = argparse.ArgumentParser(
        description="IF期货回测 - 支持主力合约自动切换",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
    # 完整回测 (2019-2023)
    python -m examples.data_conversion.run_backtest_rollover \\
        --start-date 2019-01-01 --end-date 2023-12-31 --report backtest.html

    # 指定主力合约缓存文件
    python -m examples.data_conversion.run_backtest_rollover \\
        --start-date 2019-01-01 --end-date 2023-12-31 \\
        --main-contracts-file main_contracts.json
        """,
    )

    parser.add_argument(
        "--cache-dir",
        "-c",
        type=str,
        default="./examples/data_conversion/data/parquet",
        help="Parquet 数据目录",
    )
    parser.add_argument(
        "--start-date",
        type=str,
        default="2019-01-01",
        help="开始日期，格式 YYYY-MM-DD",
    )
    parser.add_argument(
        "--end-date",
        type=str,
        default="2023-12-31",
        help="结束日期，格式 YYYY-MM-DD",
    )
    parser.add_argument(
        "--balance",
        "-b",
        type=float,
        default=1000000,
        help="初始资金（默认: 1000000）",
    )
    parser.add_argument(
        "--log-level",
        "-l",
        type=str,
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="日志级别（默认: INFO）",
    )
    parser.add_argument(
        "--report",
        "-r",
        type=str,
        default=None,
        help="HTML 报告输出路径",
    )
    parser.add_argument(
        "--main-contracts-file",
        type=str,
        default=None,
        help="主力合约映射缓存文件（JSON格式）",
    )

    args = parser.parse_args()

    run_backtest_with_rollover(
        cache_dir=Path(args.cache_dir),
        start_date=args.start_date,
        end_date=args.end_date,
        starting_balance=Decimal(str(args.balance)),
        log_level=args.log_level,
        output_report=args.report,
        main_contracts_file=args.main_contracts_file,
    )


if __name__ == "__main__":
    main()
