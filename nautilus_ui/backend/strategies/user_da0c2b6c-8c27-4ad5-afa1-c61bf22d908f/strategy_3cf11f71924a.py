from decimal import Decimal

from nautilus_trader.config import StrategyConfig
from nautilus_trader.indicators.averages import ExponentialMovingAverage
from nautilus_trader.model.data import QuoteTick
from nautilus_trader.model.enums import OrderSide
from nautilus_trader.model.enums import PositionSide
from nautilus_trader.model.identifiers import InstrumentId
from nautilus_trader.trading.strategy import Strategy


class SimpleMACrossoverConfig(StrategyConfig, frozen=True):
    """Configuration for Simple Moving Average Crossover strategy."""

    instrument_id: str = "IF2409.CFFEX"
    fast_period: int = 200
    slow_period: int = 500
    trade_size: Decimal = Decimal("1")


class SimpleMACrossover(Strategy):
    """
    Simple EMA Crossover strategy on QuoteTick data (mid-price).

    Uses two EMAs on mid price (bid+ask)/2:
    - Golden cross (fast crosses above slow): go long
    - Death cross (fast crosses below slow): go short
    """

    def __init__(self, config: SimpleMACrossoverConfig) -> None:
        super().__init__(config)
        self._instrument_id = InstrumentId.from_str(config.instrument_id)
        self._trade_size = config.trade_size

        self._fast_ema = ExponentialMovingAverage(config.fast_period)
        self._slow_ema = ExponentialMovingAverage(config.slow_period)

        self._prev_fast: float | None = None
        self._prev_slow: float | None = None

    def on_start(self) -> None:
        self.subscribe_quote_ticks(self._instrument_id)

    def on_quote_tick(self, tick: QuoteTick) -> None:
        bid = float(tick.bid_price)
        ask = float(tick.ask_price)
        if bid <= 0 or ask <= 0:
            return
        mid = (bid + ask) / 2

        self._fast_ema.update_raw(mid)
        self._slow_ema.update_raw(mid)

        if not self._fast_ema.initialized or not self._slow_ema.initialized:
            self._prev_fast = self._fast_ema.value
            self._prev_slow = self._slow_ema.value
            return

        fast = self._fast_ema.value
        slow = self._slow_ema.value
        prev_fast = self._prev_fast
        prev_slow = self._prev_slow

        self._prev_fast = fast
        self._prev_slow = slow

        if prev_fast is None or prev_slow is None:
            return

        golden_cross = (prev_fast <= prev_slow) and (fast > slow)
        death_cross = (prev_fast >= prev_slow) and (fast < slow)

        instrument = self.cache.instrument(self._instrument_id)
        if instrument is None:
            return

        open_positions = self.cache.positions_open(instrument_id=self._instrument_id)
        current_side = PositionSide.FLAT
        if open_positions:
            current_side = open_positions[0].side

        if golden_cross and current_side != PositionSide.LONG:
            if current_side == PositionSide.SHORT:
                for pos in open_positions:
                    self.close_position(pos)
            order = self.order_factory.market(
                instrument_id=self._instrument_id,
                order_side=OrderSide.BUY,
                quantity=instrument.make_qty(self._trade_size),
            )
            self.submit_order(order)

        elif death_cross and current_side != PositionSide.SHORT:
            if current_side == PositionSide.LONG:
                for pos in open_positions:
                    self.close_position(pos)
            order = self.order_factory.market(
                instrument_id=self._instrument_id,
                order_side=OrderSide.SELL,
                quantity=instrument.make_qty(self._trade_size),
            )
            self.submit_order(order)

    def on_stop(self) -> None:
        self.close_all_positions(self._instrument_id)

    def on_reset(self) -> None:
        self._fast_ema.reset()
        self._slow_ema.reset()
        self._prev_fast = None
        self._prev_slow = None
