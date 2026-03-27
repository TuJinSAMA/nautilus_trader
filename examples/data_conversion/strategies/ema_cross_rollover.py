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
IF期货EMA交叉策略 - 支持主力合约自动切换

自动跟踪主力合约，在合约切换时自动平仓并转移到新合约继续交易。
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
from nautilus_trader.model.events import PositionClosed
from nautilus_trader.model.events import PositionOpened
from nautilus_trader.model.identifiers import InstrumentId
from nautilus_trader.model.instruments import Instrument
from nautilus_trader.model.orders import MarketOrder
from nautilus_trader.model.orders import TrailingStopMarketOrder
from nautilus_trader.trading.strategy import Strategy


class EMACrossRolloverConfig(StrategyConfig, frozen=True):
    """
    Configuration for ``EMACrossRollover`` instances.

    Parameters
    ----------
    instrument_ids : list[InstrumentId]
        所有需要订阅的合约ID列表（如 [IF1901.CFFEX, IF1902.CFFEX, ...]）。
    main_contract_map : dict[str, str]
        日期到主力合约的映射，如 {"2019-01-02": "IF1901", "2019-01-15": "IF1902", ...}。
    bar_type : BarType
        Bar 类型（使用 INTERNAL 从 QuoteTick 实时聚合）。
    trade_size : Decimal
        每次交易的合约数量。
    fast_ema_period : int
        快 EMA 周期。
    slow_ema_period : int
        慢 EMA 周期。
    atr_period : int
        ATR 周期。
    trailing_atr_multiple : float
        ATR 移动止损倍数。
    """

    instrument_ids: list[InstrumentId]
    main_contract_map: dict[str, str]
    bar_type: BarType
    trade_size: Decimal = Decimal("1")
    fast_ema_period: PositiveInt = 10
    slow_ema_period: PositiveInt = 20
    atr_period: PositiveInt = 14
    trailing_atr_multiple: PositiveFloat = 2.0


class EMACrossRollover(Strategy):
    """
    EMA交叉趋势跟踪策略 - 支持主力合约自动切换。

    特点：
    1. 自动跟踪主力合约
    2. 在主力合约切换时自动平仓旧合约
    3. 在新主力合约上继续交易
    4. 保留 EMA 交叉入场 + ATR 移动止损逻辑

    入场逻辑：
    - 快 EMA 上穿慢 EMA 时做多（金叉）
    - 快 EMA 下穿慢 EMA 时做空（死叉）

    止损逻辑：
    - 入场后设置 ATR × trailing_atr_multiple 的移动止损
    """

    def __init__(self, config: EMACrossRolloverConfig) -> None:
        PyCondition.is_true(
            config.fast_ema_period < config.slow_ema_period,
            "{config.fast_ema_period=} must be less than {config.slow_ema_period=}",
        )
        super().__init__(config)

        self._main_contract_map = config.main_contract_map
        self._current_main_symbol: str | None = None
        self._last_date_str: str | None = None

        self.instruments: dict[InstrumentId, Instrument] = {}

        self._ema_fast: dict[InstrumentId, ExponentialMovingAverage] = {}
        self._ema_slow: dict[InstrumentId, ExponentialMovingAverage] = {}
        self._atr: dict[InstrumentId, AverageTrueRange] = {}

        self._prev_fast_above_slow: dict[InstrumentId, bool | None] = {}
        self._position_id_by_instrument: dict[InstrumentId, str] = {}
        self._trailing_stop_by_position: dict[str, TrailingStopMarketOrder] = {}

    def on_start(self) -> None:
        """策略启动时的初始化。"""
        for instrument_id in self.config.instrument_ids:
            instrument = self.cache.instrument(instrument_id)
            if instrument is None:
                self.log.error(f"Could not find instrument for {instrument_id}")
                continue

            self.instruments[instrument_id] = instrument

            self._ema_fast[instrument_id] = ExponentialMovingAverage(self.config.fast_ema_period)
            self._ema_slow[instrument_id] = ExponentialMovingAverage(self.config.slow_ema_period)
            self._atr[instrument_id] = AverageTrueRange(self.config.atr_period)

            bar_type = BarType.from_str(f"{instrument_id.symbol}.CFFEX-1-MINUTE-MID-INTERNAL")
            self.register_indicator_for_bars(bar_type, self._ema_fast[instrument_id])
            self.register_indicator_for_bars(bar_type, self._ema_slow[instrument_id])
            self.register_indicator_for_bars(bar_type, self._atr[instrument_id])

            self.subscribe_bars(bar_type)
            self.subscribe_quote_ticks(instrument_id)

            self._prev_fast_above_slow[instrument_id] = None

        self.log.info(f"Subscribed to {len(self.config.instrument_ids)} instruments")

    def on_stop(self) -> None:
        """策略停止时的清理。"""
        for instrument_id in self.config.instrument_ids:
            self.cancel_all_orders(instrument_id)
            self.close_all_positions(instrument_id)

            bar_type = BarType.from_str(f"{instrument_id.symbol}.CFFEX-1-MINUTE-MID-INTERNAL")
            self.unsubscribe_bars(bar_type)
            self.unsubscribe_quote_ticks(instrument_id)

    def on_reset(self) -> None:
        """策略重置。"""
        for instrument_id in self.config.instrument_ids:
            self._ema_fast[instrument_id].reset()
            self._ema_slow[instrument_id].reset()
            self._atr[instrument_id].reset()
            self._prev_fast_above_slow[instrument_id] = None

        self._position_id_by_instrument.clear()
        self._trailing_stop_by_position.clear()

    def on_instrument(self, instrument: Instrument) -> None:
        """接收到合约信息时。"""

    def on_quote_tick(self, tick: QuoteTick) -> None:
        """接收到报价 tick 时。"""

    def on_bar(self, bar: Bar) -> None:
        """接收到 Bar 数据时的处理逻辑。"""
        instrument_id = bar.bar_type.instrument_id

        ts_event_dt = bar.ts_event
        from datetime import datetime

        date_str = datetime.utcfromtimestamp(ts_event_dt / 1_000_000_000).strftime("%Y-%m-%d")

        if date_str in self._main_contract_map:
            expected_main = self._main_contract_map[date_str]
            expected_main_id = InstrumentId.from_str(f"{expected_main}.CFFEX")

            if expected_main_id != instrument_id:
                if self._current_main_symbol and self._current_main_symbol not in [
                    expected_main,
                    None,
                ]:
                    pass

                if self._should_switch_main_contract(date_str, instrument_id):
                    self._handle_contract_rollover(instrument_id, expected_main_id)
                    return

        if not self._is_main_contract(instrument_id, date_str):
            return

        if instrument_id not in self._ema_fast:
            return

        if not self._indicators_initialized(instrument_id):
            self.log.info(
                f"Waiting for indicators to warm up for {instrument_id.symbol}",
                color=LogColor.BLUE,
            )
            self._prev_fast_above_slow[instrument_id] = None
            return

        if bar.is_single_price():
            return

        fast_value = self._ema_fast[instrument_id].value
        slow_value = self._ema_slow[instrument_id].value
        fast_above_slow = fast_value >= slow_value

        portfolio_flat = self.portfolio.is_flat(instrument_id)

        if portfolio_flat:
            prev = self._prev_fast_above_slow[instrument_id]
            crossover_up = prev is False and fast_above_slow
            crossover_down = prev is True and not fast_above_slow

            if crossover_up:
                self._entry_buy(instrument_id)
            elif crossover_down:
                self._entry_sell(instrument_id)

        self._prev_fast_above_slow[instrument_id] = fast_above_slow
        self._last_date_str = date_str

    def _should_switch_main_contract(
        self, date_str: str, current_instrument_id: InstrumentId
    ) -> bool:
        """判断是否应该切换主力合约。"""
        if date_str not in self._main_contract_map:
            return False

        expected_main = self._main_contract_map[date_str]
        current_symbol = current_instrument_id.symbol.value

        if self._current_main_symbol is None:
            self._current_main_symbol = expected_main
            self.log.info(f"Initial main contract set: {expected_main}")
            return False

        return expected_main != self._current_main_symbol

    def _handle_contract_rollover(
        self, old_instrument_id: InstrumentId, new_main_id: InstrumentId
    ) -> None:
        """处理合约换月。"""
        old_symbol = old_instrument_id.symbol.value
        new_symbol = new_main_id.symbol.value

        self.log.info(
            f"Contract rollover detected: {old_symbol} -> {new_symbol}",
            color=LogColor.YELLOW,
        )

        if not self.portfolio.is_flat(old_instrument_id):
            self.close_all_positions(old_instrument_id)
            self.log.info(f"Closed all positions for {old_symbol}")

        self._current_main_symbol = new_symbol
        self.log.info(f"Switched to new main contract: {new_symbol}")

    def _is_main_contract(self, instrument_id: InstrumentId, date_str: str) -> bool:
        """检查当前合约是否为主力合约。"""
        if date_str not in self._main_contract_map:
            return True

        expected_main = self._main_contract_map[date_str]
        current_symbol = instrument_id.symbol.value

        if self._current_main_symbol is None:
            self._current_main_symbol = expected_main

        return current_symbol == expected_main

    def _indicators_initialized(self, instrument_id: InstrumentId) -> bool:
        """检查指标是否已初始化。"""
        return (
            self._ema_fast[instrument_id].initialized
            and self._ema_slow[instrument_id].initialized
            and self._atr[instrument_id].initialized
        )

    def _entry_buy(self, instrument_id: InstrumentId) -> None:
        """做多入场。"""
        if instrument_id not in self.instruments:
            return

        instrument = self.instruments[instrument_id]

        order: MarketOrder = self.order_factory.market(
            instrument_id=instrument_id,
            order_side=OrderSide.BUY,
            quantity=instrument.make_qty(self.config.trade_size),
        )

        self.submit_order(order)
        self.log.info(
            f"Entry BUY order submitted: {order.client_order_id} for {instrument_id.symbol}"
        )

    def _entry_sell(self, instrument_id: InstrumentId) -> None:
        """做空入场。"""
        if instrument_id not in self.instruments:
            return

        instrument = self.instruments[instrument_id]

        order: MarketOrder = self.order_factory.market(
            instrument_id=instrument_id,
            order_side=OrderSide.SELL,
            quantity=instrument.make_qty(self.config.trade_size),
        )

        self.submit_order(order)
        self.log.info(
            f"Entry SELL order submitted: {order.client_order_id} for {instrument_id.symbol}"
        )

    def _set_trailing_stop_sell(self, instrument_id: InstrumentId, position_id: str) -> None:
        """为多头仓位设置移动止损（卖出平仓）。"""
        if instrument_id not in self.instruments:
            return

        instrument = self.instruments[instrument_id]
        offset = self._atr[instrument_id].value * self.config.trailing_atr_multiple
        offset_precision = min(instrument.price_precision, 1)

        order: TrailingStopMarketOrder = self.order_factory.trailing_stop_market(
            instrument_id=instrument_id,
            order_side=OrderSide.SELL,
            quantity=instrument.make_qty(self.config.trade_size),
            trailing_offset=Decimal(f"{offset:.{offset_precision}f}"),
            trailing_offset_type=TrailingOffsetType.PRICE,
            trigger_type=TriggerType.DEFAULT,
            reduce_only=True,
        )

        self._trailing_stop_by_position[position_id] = order
        self.submit_order(order, position_id=position_id)
        self.log.info(
            f"Trailing stop SELL set: offset={offset:.2f}, position={position_id}, instrument={instrument_id.symbol}"
        )

    def _set_trailing_stop_buy(self, instrument_id: InstrumentId, position_id: str) -> None:
        """为空头仓位设置移动止损（买入平仓）。"""
        if instrument_id not in self.instruments:
            return

        instrument = self.instruments[instrument_id]
        offset = self._atr[instrument_id].value * self.config.trailing_atr_multiple
        offset_precision = min(instrument.price_precision, 1)

        order: TrailingStopMarketOrder = self.order_factory.trailing_stop_market(
            instrument_id=instrument_id,
            order_side=OrderSide.BUY,
            quantity=instrument.make_qty(self.config.trade_size),
            trailing_offset=Decimal(f"{offset:.{offset_precision}f}"),
            trailing_offset_type=TrailingOffsetType.PRICE,
            trigger_type=TriggerType.DEFAULT,
            reduce_only=True,
        )

        self._trailing_stop_by_position[position_id] = order
        self.submit_order(order, position_id=position_id)
        self.log.info(
            f"Trailing stop BUY set: offset={offset:.2f}, position={position_id}, instrument={instrument_id.symbol}"
        )

    def on_data(self, data: Data) -> None:
        """接收到自定义数据时。"""

    def on_event(self, event: Event) -> None:
        """接收到事件时的处理逻辑。"""
        if isinstance(event, PositionOpened):
            instrument_id = event.instrument_id
            position_id = event.position_id

            if position_id in self._trailing_stop_by_position:
                return

            self._position_id_by_instrument[instrument_id] = position_id

            if event.entry == OrderSide.BUY:
                self._set_trailing_stop_sell(instrument_id, position_id)
            elif event.entry == OrderSide.SELL:
                self._set_trailing_stop_buy(instrument_id, position_id)

        elif isinstance(event, PositionClosed):
            position_id = event.position_id
            self.log.info(f"Position closed: {position_id}")

            if position_id in self._trailing_stop_by_position:
                del self._trailing_stop_by_position[position_id]

            instrument_id = event.instrument_id
            if instrument_id in self._position_id_by_instrument:
                del self._position_id_by_instrument[instrument_id]

    def on_save(self) -> dict[str, bytes]:
        """保存策略状态。"""
        return {}

    def on_load(self, state: dict[str, bytes]) -> None:
        """加载策略状态。"""

    def on_dispose(self) -> None:
        """释放策略资源。"""
