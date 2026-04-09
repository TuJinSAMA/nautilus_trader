
from dataclasses import dataclass
from nautilus_trader.config import StrategyConfig
from nautilus_trader.trading.strategy import Strategy


@dataclass(frozen=True)
class EmaCrossConfig(StrategyConfig):
    fast_period: int = 10
    slow_period: int = 20


class EmaCrossStrategy(Strategy):
    """EMA crossover strategy."""
    
    def on_start(self):
        pass
    
    def on_bar(self, bar):
        pass
    
    def on_stop(self):
        pass
