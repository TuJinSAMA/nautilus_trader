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
IF期货EMA交叉策略

基于 EMA 金叉/死叉的趋势跟踪策略，使用 ATR 移动止损。
"""

from __future__ import annotations

from decimal import Decimal

from nautilus_trader.common.enums import LogColor
from nautilus_trader.config import PositiveFloat
from nautilus_trader.config import PositiveInt
from nautilus_trader.config import StrategyConfig
from nautilus_trader.core.correctness import PyCondition
from nautilus_trader.core.data import Data
from nautilus_trader.core.message import Event
from nautilus_trader.indicators import AverageTrueRange
from nautilus_trader.indicators import ExponentialMovingAverage
from nautilus_trader.model.data import Bar
from nautilus_trader.model.data import BarType
from nautilus_trader.model.data import QuoteTick
from nautilus_trader.model.enums import OrderSide
from nautilus_trader.model.enums import TrailingOffsetType
from nautilus_trader.model.enums import TriggerType
from nautilus_trader.model.events import OrderFilled
from nautilus_trader.model.events import PositionChanged
from nautilus_trader.model.events import PositionClosed
from nautilus_trader.model.events import PositionOpened
from nautilus_trader.model.identifiers import InstrumentId
from nautilus_trader.model.instruments import Instrument
from nautilus_trader.model.orders import MarketOrder
from nautilus_trader.model.orders import TrailingStopMarketOrder
from nautilus_trader.trading.strategy import Strategy


class EMACrossConfig(StrategyConfig, frozen=True):
    """
    Configuration for ``EMACross`` instances.

    Parameters
    ----------
    instrument_id : InstrumentId
        The instrument ID for the strategy.
    bar_type : BarType
        The bar type for the strategy (e.g., "IF1901.CFFEX-1-MINUTE-MID-INTERNAL").
    trade_size : Decimal
        The position size per trade (number of contracts).
    fast_ema_period : int, default 10
        The fast EMA period.
    slow_ema_period : int, default 20
        The slow EMA period.
    atr_period : int, default 14
        The ATR period for trailing stop calculation.
    trailing_atr_multiple : float, default 2.0
        The ATR multiple for trailing stop distance.
    """

    instrument_id: InstrumentId
    bar_type: BarType
    trade_size: Decimal = Decimal("1")
    fast_ema_period: PositiveInt = 10
    slow_ema_period: PositiveInt = 20
    atr_period: PositiveInt = 14
    trailing_atr_multiple: PositiveFloat = 2.0


class EMACross(Strategy):
    """
    EMA交叉趋势跟踪策略。

    入场逻辑：
    - 快EMA上穿慢EMA时做多（金叉）
    - 快EMA下穿慢EMA时做空（死叉）

    止损逻辑：
    - 入场后设置 ATR × trailing_atr_multiple 的移动止损

    Parameters
    ----------
    config : EMACrossConfig
        The configuration for the instance.

    Raises
    ------
    ValueError
        If `config.fast_ema_period` is not less than `config.slow_ema_period`.
    """

    def __init__(self, config: EMACrossConfig) -> None:
        PyCondition.is_true(
            config.fast_ema_period < config.slow_ema_period,
            "{config.fast_ema_period=} must be less than {config.slow_ema_period=}",
        )
        super().__init__(config)

        self.instrument: Instrument | None = None

        self.fast_ema = ExponentialMovingAverage(config.fast_ema_period)
        self.slow_ema = ExponentialMovingAverage(config.slow_ema_period)
        self.atr = AverageTrueRange(config.atr_period)

        self.entry_order: MarketOrder | None = None
        self.trailing_stop: TrailingStopMarketOrder | None = None
        self.position_id = None

        self.prev_fast_above_slow: bool | None = None

    def on_start(self) -> None:
        """策略启动时的初始化。"""
        self.instrument = self.cache.instrument(self.config.instrument_id)
        if self.instrument is None:
            self.log.error(f"Could not find instrument for {self.config.instrument_id}")
            self.stop()
            return

        self.register_indicator_for_bars(self.config.bar_type, self.fast_ema)
        self.register_indicator_for_bars(self.config.bar_type, self.slow_ema)
        self.register_indicator_for_bars(self.config.bar_type, self.atr)

        self.subscribe_bars(self.config.bar_type)
        self.subscribe_quote_ticks(self.config.instrument_id)

    def on_stop(self) -> None:
        """策略停止时的清理。"""
        self.cancel_all_orders(self.config.instrument_id)
        self.close_all_positions(self.config.instrument_id)

        self.unsubscribe_bars(self.config.bar_type)
        self.unsubscribe_quote_ticks(self.config.instrument_id)

    def on_reset(self) -> None:
        """策略重置。"""
        self.fast_ema.reset()
        self.slow_ema.reset()
        self.atr.reset()
        self.entry_order = None
        self.trailing_stop = None
        self.position_id = None
        self.prev_fast_above_slow = None

    def on_instrument(self, instrument: Instrument) -> None:
        """接收到合约信息时。"""

    def on_quote_tick(self, tick: QuoteTick) -> None:
        """接收到报价tick 时。"""

    def on_bar(self, bar: Bar) -> None:
        """
        接收到 Bar 数据时的处理逻辑。

        Parameters
        ----------
        bar : Bar
            收到的 Bar 数据
        """
        if not self.indicators_initialized():
            self.log.info(
                f"Waiting for indicators to warm up [{self.cache.bar_count(self.config.bar_type)}]",
                color=LogColor.BLUE,
            )
            self.prev_fast_above_slow = None
            return

        if bar.is_single_price():
            return

        fast_above_slow = self.fast_ema.value >= self.slow_ema.value

        if self.portfolio.is_flat(self.config.instrument_id):
            crossover_up = self.prev_fast_above_slow is False and fast_above_slow
            crossover_down = self.prev_fast_above_slow is True and not fast_above_slow

            if crossover_up:
                self._entry_buy()
            elif crossover_down:
                self._entry_sell()

        self.prev_fast_above_slow = fast_above_slow

    def _entry_buy(self) -> None:
        """做多入场。"""
        if self.instrument is None:
            return

        order: MarketOrder = self.order_factory.market(
            instrument_id=self.config.instrument_id,
            order_side=OrderSide.BUY,
            quantity=self.instrument.make_qty(self.config.trade_size),
        )

        self.entry_order = order
        self.submit_order(order)
        self.log.info(f"Entry BUY order submitted: {order.client_order_id}")

    def _entry_sell(self) -> None:
        """做空入场。"""
        if self.instrument is None:
            return

        order: MarketOrder = self.order_factory.market(
            instrument_id=self.config.instrument_id,
            order_side=OrderSide.SELL,
            quantity=self.instrument.make_qty(self.config.trade_size),
        )

        self.entry_order = order
        self.submit_order(order)
        self.log.info(f"Entry SELL order submitted: {order.client_order_id}")

    def _set_trailing_stop_sell(self) -> None:
        """为多头仓位设置移动止损（卖出平仓）。"""
        if self.instrument is None or self.position_id is None:
            return

        offset = self.atr.value * self.config.trailing_atr_multiple
        offset_precision = min(self.instrument.price_precision, 1)

        order: TrailingStopMarketOrder = self.order_factory.trailing_stop_market(
            instrument_id=self.config.instrument_id,
            order_side=OrderSide.SELL,
            quantity=self.instrument.make_qty(self.config.trade_size),
            trailing_offset=Decimal(f"{offset:.{offset_precision}f}"),
            trailing_offset_type=TrailingOffsetType.PRICE,
            trigger_type=TriggerType.DEFAULT,
            reduce_only=True,
        )

        self.trailing_stop = order
        self.submit_order(order, position_id=self.position_id)
        self.log.info(f"Trailing stop SELL set: offset={offset:.2f}, position={self.position_id}")

    def _set_trailing_stop_buy(self) -> None:
        """为空头仓位设置移动止损（买入平仓）。"""
        if self.instrument is None or self.position_id is None:
            return

        offset = self.atr.value * self.config.trailing_atr_multiple
        offset_precision = min(self.instrument.price_precision, 1)

        order: TrailingStopMarketOrder = self.order_factory.trailing_stop_market(
            instrument_id=self.config.instrument_id,
            order_side=OrderSide.BUY,
            quantity=self.instrument.make_qty(self.config.trade_size),
            trailing_offset=Decimal(f"{offset:.{offset_precision}f}"),
            trailing_offset_type=TrailingOffsetType.PRICE,
            trigger_type=TriggerType.DEFAULT,
            reduce_only=True,
        )

        self.trailing_stop = order
        self.submit_order(order, position_id=self.position_id)
        self.log.info(f"Trailing stop BUY set: offset={offset:.2f}, position={self.position_id}")

    def on_data(self, data: Data) -> None:
        """接收到自定义数据时。"""

    def on_event(self, event: Event) -> None:
        """
        接收到事件时的处理逻辑。

        Parameters
        ----------
        event : Event
            收到的事件
        """
        if isinstance(event, OrderFilled):
            if self.trailing_stop and event.client_order_id == self.trailing_stop.client_order_id:
                self.log.info(f"Trailing stop filled: {event.client_order_id}")

        if isinstance(event, PositionOpened | PositionChanged):
            if self.trailing_stop:
                return

            if self.entry_order and event.opening_order_id == self.entry_order.client_order_id:
                self.position_id = event.position_id

                if event.entry == OrderSide.BUY:
                    self._set_trailing_stop_sell()
                elif event.entry == OrderSide.SELL:
                    self._set_trailing_stop_buy()

        elif isinstance(event, PositionClosed):
            self.log.info(f"Position closed: {event.position_id}")
            self.position_id = None
            self.entry_order = None
            self.trailing_stop = None

    def on_save(self) -> dict[str, bytes]:
        """保存策略状态。"""
        return {}

    def on_load(self, state: dict[str, bytes]) -> None:
        """加载策略状态。"""

    def on_dispose(self) -> None:
        """释放策略资源。"""
