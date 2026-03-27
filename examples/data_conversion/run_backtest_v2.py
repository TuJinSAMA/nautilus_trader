# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2015-2026 Nautech Systems Pty Ltd. All rights reserved.
#  https://nautechsystems.io#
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

支持多日、多合约回测，EMA交叉策略。

用法:
    # 单日测试
    python -m examples.data_conversion.run_backtest_v2 --date 2019-01-02 --symbol IF1901

    # 多日回测（自动跟踪主力合约）
    python -m examples.data_conversion.run_backtest_v2 --start-date 2019-01-01 --end-date 2019-12-31

    # 完整回测
    python -m examples.data_conversion.run_backtest_v2 --start-date 2019-01-01 --end-date 2023-12-31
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
from examples.data_conversion.if_main_contract import get_trading_dates
from examples.data_conversion.strategies.buy_and_hold import BuyAndHold
from examples.data_conversion.strategies.buy_and_hold import BuyAndHoldConfig
from examples.data_conversion.strategies.ema_cross import EMACross
from examples.data_conversion.strategies.ema_cross import EMACrossConfig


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


def run_backtest_single_day(
    cache_dir: Path,
    symbol: str,
    date: str,
    strategy: str = "buy_and_hold",
    starting_balance: Decimal = Decimal("1000000"),
    log_level: str = "INFO",
    output_report: str | None = None,
) -> None:
    """
    运行单日回测。
    """
    print("=" * 70)
    print(f"IF期货回测 - {strategy} 策略")
    print(f"合约: {symbol}, 日期: {date}")
    print("=" * 70)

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

    instrument_id = InstrumentId.from_str(f"{symbol}.CFFEX")

    print(f"\n正在加载数据: {symbol} @ {date}")
    quotes = load_quote_ticks(cache_dir, symbol, date, instrument_id)

    if not quotes:
        print("错误: 未找到数据")
        return

    print(f"已加载 {len(quotes)} 条 QuoteTick")

    engine.add_data(quotes)

    if strategy == "buy_and_hold":
        strategy_config = BuyAndHoldConfig(
            instrument_id=instrument_id,
            trade_size=Decimal("1"),
        )
        strat = BuyAndHold(strategy_config)
    elif strategy == "ema_cross":
        bar_type = BarType.from_str(f"{symbol}.CFFEX-1-MINUTE-MID-INTERNAL")
        strategy_config = EMACrossConfig(
            instrument_id=instrument_id,
            bar_type=bar_type,
            trade_size=Decimal("1"),
            fast_ema_period=10,
            slow_ema_period=20,
            atr_period=14,
            trailing_atr_multiple=2.0,
        )
        strat = EMACross(strategy_config)
    else:
        raise ValueError(f"未知策略: {strategy}")

    engine.add_strategy(strat)

    print("\n开始回测...")
    engine.run()

    print("\n" + "=" * 70)
    print("回测完成")
    print("=" * 70)

    _print_results(engine, venue)

    if output_report:
        _generate_report(engine, output_report, symbol)


def run_backtest_multi_day(
    cache_dir: Path,
    symbol: str,
    start_date: str,
    end_date: str,
    strategy: str = "ema_cross",
    starting_balance: Decimal = Decimal("1000000"),
    log_level: str = "INFO",
    output_report: str | None = None,
) -> None:
    """
    运行多日回测（指定单一合约）。

    Parameters
    ----------
    cache_dir : Path
        Parquet 数据目录
    symbol : str
        合约代码（如 IF1901）
    start_date : str
        开始日期
    end_date : str
        结束日期
    strategy : str
        策略类型
    starting_balance : Decimal
        初始资金
    log_level : str
        日志级别
    output_report : str | None
        HTML 报告路径
    """
    print("=" * 70)
    print(f"IF期货回测 - {strategy} 策略")
    print(f"合约: {symbol}, 日期范围: {start_date} ~ {end_date}")
    print("=" * 70)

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

    trading_dates = get_trading_dates(cache_dir, start_date, end_date)
    print(f"\n共 {len(trading_dates)} 个交易日")

    instrument_id = InstrumentId.from_str(f"{symbol}.CFFEX")

    total_quotes = 0

    for i, date in enumerate(trading_dates):
        quotes = load_quote_ticks(cache_dir, symbol, date, instrument_id)

        if not quotes:
            continue

        engine.add_data(quotes)
        total_quotes += len(quotes)

        if i % 50 == 0 or i == len(trading_dates) - 1:
            print(
                f"已加载: {date} ({i + 1}/{len(trading_dates)}), 累计 {total_quotes} 条 QuoteTick"
            )

    print(f"\n总计加载 {total_quotes} 条 QuoteTick")

    if total_quotes == 0:
        print("错误: 未找到数据")
        return

    if strategy == "buy_and_hold":
        strategy_config = BuyAndHoldConfig(
            instrument_id=instrument_id,
            trade_size=Decimal("1"),
        )
        strat = BuyAndHold(strategy_config)
    elif strategy == "ema_cross":
        bar_type = BarType.from_str(f"{symbol}.CFFEX-1-MINUTE-MID-INTERNAL")
        strategy_config = EMACrossConfig(
            instrument_id=instrument_id,
            bar_type=bar_type,
            trade_size=Decimal("1"),
            fast_ema_period=10,
            slow_ema_period=20,
            atr_period=14,
            trailing_atr_multiple=2.0,
        )
        strat = EMACross(strategy_config)
    else:
        raise ValueError(f"未知策略: {strategy}")

    engine.add_strategy(strat)

    print("\n开始回测...")
    engine.run()

    print("\n" + "=" * 70)
    print("回测完成")
    print("=" * 70)

    _print_results(engine, venue)

    if output_report:
        _generate_report(engine, output_report, f"{symbol}_{start_date}_{end_date}")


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
        description="IF期货回测",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
    # 单日测试
    python -m examples.data_conversion.run_backtest_v2 --date 2019-01-02 --symbol IF1901

    # 多日回测（指定合约）
    python -m examples.data_conversion.run_backtest_v2 --start-date 2019-01-01 --end-date 2019-03-31 --symbol IF1901

    # 完整合约周期回测
    python -m examples.data_conversion.run_backtest_v2 --start-date 2019-01-01 --end-date 2019-04-15 --symbol IF1904 --report backtest.html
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
        "--symbol",
        "-s",
        type=str,
        required=True,
        help="合约代码（如 IF1901）",
    )
    parser.add_argument(
        "--date",
        "-d",
        type=str,
        default=None,
        help="单日测试日期，格式 YYYY-MM-DD",
    )
    parser.add_argument(
        "--start-date",
        type=str,
        default=None,
        help="开始日期，格式 YYYY-MM-DD",
    )
    parser.add_argument(
        "--end-date",
        type=str,
        default=None,
        help="结束日期，格式 YYYY-MM-DD",
    )
    parser.add_argument(
        "--strategy",
        type=str,
        default="ema_cross",
        choices=["buy_and_hold", "ema_cross"],
        help="策略类型（默认: ema_cross）",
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

    args = parser.parse_args()

    cache_dir = Path(args.cache_dir)

    if args.date:
        run_backtest_single_day(
            cache_dir=cache_dir,
            symbol=args.symbol,
            date=args.date,
            strategy=args.strategy,
            starting_balance=Decimal(str(args.balance)),
            log_level=args.log_level,
            output_report=args.report,
        )
    elif args.start_date and args.end_date:
        run_backtest_multi_day(
            cache_dir=cache_dir,
            symbol=args.symbol,
            start_date=args.start_date,
            end_date=args.end_date,
            strategy=args.strategy,
            starting_balance=Decimal(str(args.balance)),
            log_level=args.log_level,
            output_report=args.report,
        )
    else:
        print("错误: 请指定 --date 或 --start-date/--end-date")
        parser.print_help()


if __name__ == "__main__":
    main()
