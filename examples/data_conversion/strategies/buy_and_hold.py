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
BuyAndHold 策略 - 最小化测试策略

用于验证回测基础设施是否正常工作的最简策略。
收到第一个 quote tick 时买入1手，持有到回测结束时平仓。

警告: 此策略无任何交易逻辑，仅供测试使用，不可用于实盘交易。
"""

from decimal import Decimal

from nautilus_trader.config import StrategyConfig
from nautilus_trader.core.data import Data
from nautilus_trader.core.message import Event
from nautilus_trader.model.data import QuoteTick
from nautilus_trader.model.enums import OrderSide
from nautilus_trader.model.enums import TimeInForce
from nautilus_trader.model.identifiers import InstrumentId
from nautilus_trader.model.instruments import Instrument
from nautilus_trader.model.orders import MarketOrder
from nautilus_trader.trading.strategy import Strategy


class BuyAndHoldConfig(StrategyConfig, frozen=True):
    """
    BuyAndHold 策略配置

    Parameters
    ----------
    instrument_id : InstrumentId
        交易合约ID
    trade_size : Decimal
        每次交易手数，默认1手
    """

    instrument_id: InstrumentId
    trade_size: Decimal = Decimal("1")


class BuyAndHold(Strategy):
    """
    BuyAndHold 策略 - 买入并持有

    最简策略，用于测试回测基础设施：
    - 收到第一个 quote tick 时买入指定手数
    - 持有仓位直到策略停止
    - 策略停止时自动平仓
    """

    def __init__(self, config: BuyAndHoldConfig) -> None:
        super().__init__(config)
        self.instrument: Instrument = None
        self._has_entered = False

    def on_start(self) -> None:
        """策略启动时执行"""
        self.instrument = self.cache.instrument(self.config.instrument_id)
        if self.instrument is None:
            self.log.error(f"找不到合约: {self.config.instrument_id}")
            self.stop()
            return

        self.subscribe_quote_ticks(self.config.instrument_id)
        self.log.info(f"BuyAndHold 策略已启动，合约: {self.config.instrument_id}")

    def on_quote_tick(self, tick: QuoteTick) -> None:
        """收到 quote tick 时执行"""
        if not self._has_entered:
            self._has_entered = True
            self.log.info(f"收到第一个 quote tick: bid={tick.bid_price}, ask={tick.ask_price}")
            self.buy()

    def buy(self) -> None:
        """执行买入"""
        order: MarketOrder = self.order_factory.market(
            instrument_id=self.config.instrument_id,
            order_side=OrderSide.BUY,
            quantity=self.instrument.make_qty(self.config.trade_size),
            time_in_force=TimeInForce.GTC,
        )
        self.submit_order(order)
        self.log.info(f"已提交买单: {order.client_order_id}, 数量: {self.config.trade_size}")

    def on_data(self, data: Data) -> None:
        """收到其他数据时执行"""
        pass

    def on_event(self, event: Event) -> None:
        """收到事件时执行"""
        pass

    def on_stop(self) -> None:
        """策略停止时执行"""
        if not self.portfolio.is_flat(self.config.instrument_id):
            self.close_all_positions(self.config.instrument_id)
            self.log.info("已平仓")

        self.cancel_all_orders(self.config.instrument_id)
        self.unsubscribe_quote_ticks(self.config.instrument_id)
        self.log.info("BuyAndHold 策略已停止")

    def on_reset(self) -> None:
        """策略重置时执行"""
        self._has_entered = False

    def on_save(self) -> dict[str, bytes]:
        """保存策略状态"""
        return {}

    def on_load(self, state: dict[str, bytes]) -> None:
        """加载策略状态"""
        pass

    def on_dispose(self) -> None:
        """清理资源"""
        pass
