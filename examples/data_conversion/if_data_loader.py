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
IF期货（沪深300股指期货）数据加载器

将Parquet格式数据加载到NautilusTrader QuoteTick对象。

用法:
    from examples.data_conversion.if_data_loader import IFDataLoader

    loader = IFDataLoader(cache_dir="./data_parquet")

    # 获取合约对象
    instrument = loader.get_instrument("IF2603")

    # 加载QuoteTick数据
    quotes = loader.load_quotes("IF2603")

    # 加载到回测引擎
    engine = BacktestEngine(...)
    loader.load_to_backtest(engine, ["IF2603", "IF2604"])
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pandas as pd

from nautilus_trader.backtest.engine import BacktestEngine
from nautilus_trader.model.currencies import CNY
from nautilus_trader.model.data import QuoteTick
from nautilus_trader.model.enums import AccountType, AssetClass, BookType, OmsType
from nautilus_trader.model.identifiers import InstrumentId, Symbol, Venue
from nautilus_trader.model.instruments import FuturesContract
from nautilus_trader.model.objects import Price, Quantity


def create_if_instrument(
    symbol: str,
    price_precision: int = 1,
    size_precision: int = 0,
    activation_ns: int | None = None,
    expiration_ns: int | None = None,
) -> FuturesContract:
    """
    创建IF期货合约对象

    Parameters
    ----------
    symbol : str
        合约代码，如 "IF2603"
    price_precision : int
        价格精度（IF期货的小数点位数，默认1位）
    size_precision : int
        数量精度（IF期货的手数精度，默认整数）
    activation_ns : int | None
        合约上市时间（纳秒时间戳），可选
    expiration_ns : int | None
        合约到期时间（纳秒时间戳），可选

    Returns
    -------
    FuturesContract
        期货合约对象
    """
    instrument_id = InstrumentId(symbol=Symbol(symbol), venue=Venue("CFFEX"))

    if activation_ns is None or expiration_ns is None:
        import re

        match = re.match(r"IF(\d{2})(\d{2})", symbol)
        if match:
            year = int(match.group(1))
            month = int(match.group(2))
            if year >= 50:
                full_year = 1900 + year
            else:
                full_year = 2000 + year

            from datetime import datetime, timezone

            expiration_dt = datetime(full_year, month, 15, 15, 0, 0, tzinfo=timezone.utc)
            expiration_ns = int(expiration_dt.timestamp() * 1_000_000_000)
            if activation_ns is None:
                activation_dt = datetime(full_year - 1, 12, 1, 9, 0, 0, tzinfo=timezone.utc)
                activation_ns = int(activation_dt.timestamp() * 1_000_000_000)
        else:
            import time

            activation_ns = 0
            expiration_ns = time.time_ns() + 365 * 24 * 60 * 60 * 1_000_000_000

    ts_event = activation_ns

    return FuturesContract(
        instrument_id=instrument_id,
        raw_symbol=Symbol(symbol),
        asset_class=AssetClass.INDEX,
        exchange="CFFEX",
        currency=CNY,
        price_precision=price_precision,
        price_increment=Price.from_str("0.2"),
        multiplier=Quantity.from_int(300),
        lot_size=Quantity.from_int(1),
        underlying="IF",
        activation_ns=activation_ns,
        expiration_ns=expiration_ns,
        ts_event=ts_event,
        ts_init=ts_event,
    )


class IFDataLoader:
    """
    IF期货数据加载器

    用于将Parquet格式的tick数据加载到NautilusTrader。

    Attributes
    ----------
    cache_dir : Path
        Parquet文件缓存目录

    Example
    -------
    >>> loader = IFDataLoader(cache_dir="./data_parquet")
    >>> instrument = loader.get_instrument("IF2603")
    >>> quotes = loader.load_quotes("IF2603")
    """

    VENUE = Venue("CFFEX")

    def __init__(self, cache_dir: str | Path = "./data_parquet"):
        """
        初始化数据加载器

        Parameters
        ----------
        cache_dir : str | Path
            Parquet文件缓存目录
        """
        self.cache_dir = Path(cache_dir)
        self._instruments: dict[str, FuturesContract] = {}

    def get_instrument(self, symbol: str) -> FuturesContract:
        """
        获取合约对象

        Parameters
        ----------
        symbol : str
            合约代码，如 "IF2603"

        Returns
        -------
        FuturesContract
            期货合约对象
        """
        if symbol not in self._instruments:
            self._instruments[symbol] = create_if_instrument(symbol)
        return self._instruments[symbol]

    def load_quotes(
        self,
        symbol: str,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> list[QuoteTick]:
        """
        加载QuoteTick数据

        Parameters
        ----------
        symbol : str
            合约代码
        start_date : str | None
            开始日期（格式：YYYY-MM-DD），可选
        end_date : str | None
            结束日期（格式：YYYY-MM-DD），可选

        Returns
        -------
        list[QuoteTick]
            QuoteTick列表
        """
        instrument = self.get_instrument(symbol)
        quotes: list[QuoteTick] = []

        pattern = f"*{symbol}.parquet"
        parquet_files = list(self.cache_dir.glob(pattern))

        if not parquet_files:
            pattern = f"*_{symbol}.parquet"
            parquet_files = list(self.cache_dir.glob(pattern))

        for pq_file in parquet_files:
            df = pd.read_parquet(pq_file)

            df = df[df["instrument_id"] == symbol]

            if start_date:
                ts_start = int(pd.Timestamp(start_date).timestamp() * 1_000_000_000)
                df = df[df["ts_event"] >= ts_start]
            if end_date:
                ts_end = int(pd.Timestamp(end_date).timestamp() * 1_000_000_000)
                df = df[df["ts_event"] <= ts_end]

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

    def load_to_backtest(
        self,
        engine: BacktestEngine,
        symbols: list[str],
        starting_balance: Decimal = Decimal("1000000"),
        load_quotes: bool = True,
    ) -> None:
        """
        加载数据到回测引擎

        Parameters
        ----------
        engine : BacktestEngine
            回测引擎实例
        symbols : list[str]
            合约代码列表
        starting_balance : Decimal
            初始资金（默认100万CNY）
        load_quotes : bool
            是否加载QuoteTick数据
        """
        from nautilus_trader.model.objects import Money

        has_venue = False
        for symbol in symbols:
            instrument = self.get_instrument(symbol)
            engine.add_instrument(instrument)

            if not has_venue:
                engine.add_venue(
                    venue=self.VENUE,
                    oms_type=OmsType.NETTING,
                    book_type=BookType.L1_MBP,
                    account_type=AccountType.MARGIN,
                    base_currency=CNY,
                    starting_balances=[Money(starting_balance, CNY)],
                )
                has_venue = True

            if load_quotes:
                quotes = self.load_quotes(symbol)
                if quotes:
                    engine.add_data(quotes)
                    print(f"已加载 {symbol}: {len(quotes)} 条QuoteTick")


class IFBacktestRunner:
    """
    IF期货回测运行器

    简化回测配置和运行流程。

    Example
    -------
    >>> runner = IFBacktestRunner(cache_dir="./data_parquet")
    >>> runner.load_data(["IF2603"])
    >>> runner.add_strategy(MyStrategy, MyStrategyConfig(...))
    >>> runner.run()
    """

    def __init__(
        self,
        cache_dir: str | Path = "./data_parquet",
        starting_balance: Decimal = Decimal("1000000"),
        log_level: str = "INFO",
    ):
        """
        初始化回测运行器

        Parameters
        ----------
        cache_dir : str | Path
            数据缓存目录
        starting_balance : Decimal
            初始资金
        log_level : str
            日志级别
        """
        from nautilus_trader.backtest.config import BacktestEngineConfig
        from nautilus_trader.config import LoggingConfig
        from nautilus_trader.model.identifiers import TraderId

        self.cache_dir = Path(cache_dir)
        self.starting_balance = starting_balance
        self.loader = IFDataLoader(cache_dir)

        config = BacktestEngineConfig(
            trader_id=TraderId("IF-BACKTEST-001"),
            logging=LoggingConfig(log_level=log_level),
        )

        self.engine = BacktestEngine(config=config)
        self._strategies: list = []

    def load_data(self, symbols: list[str]) -> None:
        """
        加载数据

        Parameters
        ----------
        symbols : list[str]
            合约代码列表
        """
        self.loader.load_to_backtest(
            engine=self.engine,
            symbols=symbols,
            starting_balance=self.starting_balance,
        )

    def add_strategy(self, strategy_class, strategy_config) -> None:
        """
        添加策略

        Parameters
        ----------
        strategy_class : type
            策略类
        strategy_config : StrategyConfig
            策略配置
        """
        strategy = strategy_class(strategy_config)
        self.engine.add_strategy(strategy)
        self._strategies.append(strategy)

    def run(self) -> None:
        """
        运行回测
        """
        print("开始回测...")
        self.engine.run()

    def print_results(self) -> None:
        """
        打印回测结果
        """
        from nautilus_trader.model.currencies import CNY

        print("\\n" + "=" * 60)
        print("账户报告:")
        print("=" * 60)
        print(self.engine.trader.generate_account_report(self.loader.VENUE))

        print("\\n" + "=" * 60)
        print("持仓报告:")
        print("=" * 60)
        print(self.engine.trader.generate_positions_report())

    def generate_tearsheet(self, output_path: str = "backtest_report.html") -> None:
        """
        生成回测报告

        Parameters
        ----------
        output_path : str
            输出文件路径
        """
        try:
            from nautilus_trader.analysis.tearsheet import create_tearsheet

            create_tearsheet(
                engine=self.engine,
                output_path=output_path,
            )
            print(f"报告已保存: {output_path}")
        except ImportError:
            print("请安装 plotly 以生成报告: pip install plotly")


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="IF期货数据加载器")
    parser.add_argument("--cache-dir", type=str, default="./data_parquet", help="数据缓存目录")
    parser.add_argument("--symbol", type=str, help="合约代码")
    parser.add_argument("--info", action="store_true", help="显示数据信息")

    args = parser.parse_args()

    loader = IFDataLoader(cache_dir=args.cache_dir)

    if args.symbol:
        instrument = loader.get_instrument(args.symbol)
        print(f"合约信息:")
        print(f"  ID: {instrument.id}")
        print(f"  标的: {instrument.underlying}")
        print(f"  报价货币: {instrument.quote_currency}")
        print(f"  合约乘数: {instrument.multiplier}")
        print(f"  最小变动价位: {instrument.price_increment}")
        print(f"  最小交易单位: {instrument.size_increment}")

        if args.info:
            quotes = loader.load_quotes(args.symbol)
            print(f"\\n数据信息:")
            print(f"  QuoteTick数量: {len(quotes)}")
            if quotes:
                print(f"  时间范围: {quotes[0].ts_event} - {quotes[-1].ts_event}")
