from decimal import Decimal
from nautilus_trader.config import StrategyConfig
from nautilus_trader.model.data import Bar
from nautilus_trader.model.enums import OrderSide
from nautilus_trader.model.identifiers import InstrumentId
from nautilus_trader.trading.strategy import Strategy
from nautilus_trader.indicators.averages import ExponentialMovingAverage


class IFEmaCrossoverConfig(StrategyConfig, frozen=True):
    """
    Configuration for IF EMA Crossover strategy.
    """
    instrument_id: str = "IF2409.CFFEX"
    fast_period: int = 10
    slow_period: int = 20
    trade_size: Decimal = Decimal("1")  # Number of contracts


class IFEmaCrossoverStrategy(Strategy):
    """
    A simple dual EMA crossover strategy for IF futures.
    
    - Long when fast EMA crosses above slow EMA
    - Close position when fast EMA crosses below slow EMA  
    """
    
    def __init__(self, config: IFEmaCrossoverConfig):
        super().__init__(config)
        
        # Parse instrument ID
        self.instrument_id = InstrumentId.from_str(config.instrument_id)
        
        # Create indicators
        self.fast_ema = ExponentialMovingAverage(config.fast_period)
        self.slow_ema = ExponentialMovingAverage(config.slow_period)
        
        # Track position state
        self.position_side = None  # None, 'LONG', or 'SHORT'
        
    def on_start(self):
        """Called when strategy starts"""
        self.log.info(f"Starting IF EMA Crossover strategy for {self.instrument_id}")
        
        # Subscribe to bar data
        self.subscribe_bars(self.instrument_id)
        
    def on_bar(self, bar: Bar):
        """Called on each bar update"""
        # Update indicators
        self.fast_ema.update(bar)
        self.slow_ema.update(bar)
        
        # Wait for indicators to warm up
        if not self.fast_ema.initialized or not self.slow_ema.initialized:
            return
        
        fast_value = self.fast_ema.value
        slow_value = self.slow_ema.value
        
        # Get current position
        position = self.get_position(self.instrument_id)
        
        # Trading logic
        if fast_value > slow_value:
            # Fast EMA above slow EMA - bullish signal
            if position is None or position.side != OrderSide.BUY:
                # Close any short position
                if position is not None and position.side == OrderSide.SELL:
                    self.close_position(position)
                
                # Open long position
                self.buy(
                    instrument_id=self.instrument_id,
                    quantity=self.config.trade_size,
                )
                self.log.info(f"LONG signal: Fast EMA ({fast_value:.2f}) > Slow EMA ({slow_value:.2f})")
                
        elif fast_value < slow_value:
            # Fast EMA below slow EMA - bearish signal
            if position is not None and position.side == OrderSide.BUY:
                # Close long position
                self.close_position(position)
                self.log.info(f"EXIT LONG: Fast EMA ({fast_value:.2f}) < Slow EMA ({slow_value:.2f})")
    
    def on_stop(self):
        """Called when strategy stops"""
        self.log.info("Stopping IF EMA Crossover strategy")
        
        # Close all positions
        self.close_all_positions(self.instrument_id)
