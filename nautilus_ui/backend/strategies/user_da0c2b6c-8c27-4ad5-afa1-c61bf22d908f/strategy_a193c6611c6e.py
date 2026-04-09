from collections import deque
from decimal import Decimal

from nautilus_trader.config import StrategyConfig
from nautilus_trader.model.data import QuoteTick
from nautilus_trader.model.identifiers import InstrumentId
from nautilus_trader.model.objects import Quantity
from nautilus_trader.model.enums import OrderSide
from nautilus_trader.trading.strategy import Strategy


class SimpleMAConfig(StrategyConfig, frozen=True):
    """Configuration for simple moving average strategy."""

    instrument_id: str = "IF2409.CFFEX"
    fast_period: int = 10
    slow_period: int = 30
    trade_size: Decimal = Decimal("1")


class SimpleMAStrategy(Strategy):
    """
    A simple moving average crossover strategy for IF futures using QuoteTick data.

    Computes fast and slow SMAs on mid-price (bid+ask)/2.
    Opens long when fast MA crosses above slow MA.
    Closes long when fast MA crosses below slow MA.
    """

    def __init__(self, config: SimpleMAConfig) -> None:
        super().__init__(config=config)
        self._instrument_id = InstrumentId.from_str(config.instrument_id)
        # Pre-calculate quantity to avoid string parsing in high-frequency loop
        self._trade_size_qty = Quantity.from_str(str(config.trade_size))

        from nautilus_trader.indicators import SimpleMovingAverage
        self.fast_ma = SimpleMovingAverage(int(config.fast_period))
        self.slow_ma = SimpleMovingAverage(int(config.slow_period))

        self._prev_fast: float | None = None
        self._prev_slow: float | None = None

    def on_start(self) -> None:
        self.subscribe_quote_ticks(self._instrument_id)
        self.log.info(
            f"Started SimpleMAStrategy fast={self.config.fast_period} "
            f"slow={self.config.slow_period} instrument={self.config.instrument_id}"
        )

    def on_quote_tick(self, tick: QuoteTick) -> None:
        # mid = (tick.bid_price.as_double() + tick.ask_price.as_double()) / 2.0
        # For maximum performance, use float conversion here
        mid = (float(tick.bid_price) + float(tick.ask_price)) / 2.0
        
        self.fast_ma.update_raw(mid)
        self.slow_ma.update_raw(mid)

        # Wait until indicators have received enough inputs
        if not self.fast_ma.initialized or not self.slow_ma.initialized:
            return

        fast_val = self.fast_ma.value
        slow_val = self.slow_ma.value

        if self._prev_fast is None or self._prev_slow is None:
            self._prev_fast = fast_val
            self._prev_slow = slow_val
            return

        cross_above = fast_val > slow_val and self._prev_fast <= self._prev_slow
        cross_below = fast_val < slow_val and self._prev_fast >= self._prev_slow

        if cross_above:
            if self.portfolio.is_flat(self._instrument_id):
                order = self.order_factory.market(
                    instrument_id=self._instrument_id,
                    order_side=OrderSide.BUY,
                    quantity=self._trade_size_qty,
                )
                self.submit_order(order)
                self.log.info(f"BUY signal at mid={mid:.2f}")

        elif cross_below:
            if self.portfolio.net_position(self._instrument_id) > 0:
                self.close_all_positions(self._instrument_id)
                self.log.info(f"SELL signal at mid={mid:.2f}")

        self._prev_fast = fast_val
        self._prev_slow = slow_val

    def on_stop(self) -> None:
        self.log.info("Strategy stopped")

    def on_reset(self) -> None:
        self.fast_ma.reset()
        self.slow_ma.reset()
        self._prev_fast = None
        self._prev_slow = None
