from __future__ import annotations

from typing import ClassVar

from nautilus_trader.backtest.engine import BacktestEngine
from nautilus_trader.config import BacktestEngineConfig, LoggingConfig, StrategyConfig
from nautilus_trader.model.data import Bar, BarSpecification, BarType, QuoteTick
from nautilus_trader.model.enums import AccountType, AggregationSource, BarAggregation, OmsType, PriceType
from nautilus_trader.model.identifiers import InstrumentId, Venue
from nautilus_trader.model.objects import Money
from nautilus_trader.test_kit.providers import TestInstrumentProvider
from nautilus_trader.trading.strategy import Strategy


class SignalTickObserverConfig(StrategyConfig, frozen=True):
    signal_bar_type: BarType
    instrument_id: InstrumentId


class SignalTickObserver(Strategy):
    events: ClassVar[list[tuple]] = []

    def __init__(self, config: SignalTickObserverConfig) -> None:
        super().__init__(config)
        self.pending_signal: dict[str, int | bool] | None = None

    def on_start(self) -> None:
        self.subscribe_bars(self.config.signal_bar_type)
        self.subscribe_quote_ticks(self.config.instrument_id)

    def on_bar(self, bar: Bar) -> None:
        self.pending_signal = {"ts_event": int(bar.ts_event), "used": False}
        self.events.append(("signal", int(bar.ts_event)))

    def on_quote_tick(self, tick: QuoteTick) -> None:
        signal_ready = self.pending_signal is not None and not self.pending_signal["used"]
        self.events.append(("quote", int(tick.ts_event), signal_ready))
        if signal_ready and int(tick.ts_event) > int(self.pending_signal["ts_event"]):
            self.pending_signal["used"] = True
            self.events.append(("action", int(tick.ts_event)))


class SignalExecutionBarObserverConfig(StrategyConfig, frozen=True):
    signal_bar_type: BarType
    execution_bar_type: BarType


class SignalExecutionBarObserver(Strategy):
    events: ClassVar[list[tuple]] = []

    def __init__(self, config: SignalExecutionBarObserverConfig) -> None:
        super().__init__(config)
        self.pending_signal: dict[str, int | bool] | None = None

    def on_start(self) -> None:
        self.subscribe_bars(self.config.signal_bar_type)
        self.subscribe_bars(self.config.execution_bar_type)

    def on_bar(self, bar: Bar) -> None:
        if bar.bar_type == self.config.signal_bar_type:
            self.pending_signal = {"ts_event": int(bar.ts_event), "used": False}
            self.events.append(("signal", int(bar.ts_event)))
            return

        if bar.bar_type == self.config.execution_bar_type:
            signal_ready = self.pending_signal is not None and not self.pending_signal["used"]
            self.events.append(("execution_bar", int(bar.ts_event), signal_ready))
            if signal_ready and int(bar.ts_event) > int(self.pending_signal["ts_event"]):
                self.pending_signal["used"] = True
                self.events.append(("action", int(bar.ts_event)))


def test_quote_tick_sees_signal_on_next_second_after_signal_bar() -> None:
    instrument = TestInstrumentProvider.btcusdt_perp_binance()
    signal_bar_type = BarType(
        instrument.id,
        BarSpecification(1, BarAggregation.HOUR, PriceType.LAST),
        AggregationSource.EXTERNAL,
    )
    ts_1am_ns = 1_735_692_000_000_000_000
    ts_1am_1s_ns = ts_1am_ns + 1_000_000_000

    signal_bar = Bar(
        signal_bar_type,
        instrument.make_price(100),
        instrument.make_price(101),
        instrument.make_price(99),
        instrument.make_price(100),
        instrument.make_qty(1),
        ts_1am_ns,
        ts_1am_ns,
    )
    same_time_quote = QuoteTick(
        instrument.id,
        instrument.make_price(99),
        instrument.make_price(101),
        instrument.make_qty(1),
        instrument.make_qty(1),
        ts_1am_ns,
        ts_1am_ns,
    )
    next_second_quote = QuoteTick(
        instrument.id,
        instrument.make_price(100),
        instrument.make_price(102),
        instrument.make_qty(1),
        instrument.make_qty(1),
        ts_1am_1s_ns,
        ts_1am_1s_ns,
    )

    SignalTickObserver.events = []
    engine = BacktestEngine(BacktestEngineConfig(logging=LoggingConfig(bypass_logging=True)))
    try:
        engine.add_venue(Venue("BINANCE"), OmsType.HEDGING, AccountType.MARGIN, [Money.from_str("10000 USDT")])
        engine.add_instrument(instrument)
        engine.add_data([same_time_quote, signal_bar, next_second_quote])
        engine.add_strategy(
            SignalTickObserver(
                SignalTickObserverConfig(
                    signal_bar_type=signal_bar_type,
                    instrument_id=instrument.id,
                    strategy_id="signal-tick-observer-001",
                )
            )
        )
        engine.run()
    finally:
        engine.dispose()

    assert SignalTickObserver.events == [
        ("quote", ts_1am_ns, False),
        ("signal", ts_1am_ns),
        ("quote", ts_1am_1s_ns, True),
        ("action", ts_1am_1s_ns),
    ]


def test_one_second_execution_bar_sees_signal_after_signal_bar() -> None:
    instrument = TestInstrumentProvider.btcusdt_perp_binance()
    signal_bar_type = BarType(
        instrument.id,
        BarSpecification(1, BarAggregation.HOUR, PriceType.LAST),
        AggregationSource.EXTERNAL,
    )
    execution_bar_type = BarType(
        instrument.id,
        BarSpecification(1, BarAggregation.SECOND, PriceType.LAST),
        AggregationSource.EXTERNAL,
    )
    ts_1am_ns = 1_735_692_000_000_000_000
    ts_1am_1s_ns = ts_1am_ns + 1_000_000_000

    def make_bar(bar_type: BarType, ts_ns: int) -> Bar:
        return Bar(
            bar_type,
            instrument.make_price(100),
            instrument.make_price(101),
            instrument.make_price(99),
            instrument.make_price(100),
            instrument.make_qty(1),
            ts_ns,
            ts_ns,
        )

    SignalExecutionBarObserver.events = []
    engine = BacktestEngine(BacktestEngineConfig(logging=LoggingConfig(bypass_logging=True)))
    try:
        engine.add_venue(Venue("BINANCE"), OmsType.HEDGING, AccountType.MARGIN, [Money.from_str("10000 USDT")])
        engine.add_instrument(instrument)
        engine.add_data(
            [
                make_bar(execution_bar_type, ts_1am_ns),
                make_bar(signal_bar_type, ts_1am_ns),
                make_bar(execution_bar_type, ts_1am_1s_ns),
            ]
        )
        engine.add_strategy(
            SignalExecutionBarObserver(
                SignalExecutionBarObserverConfig(
                    signal_bar_type=signal_bar_type,
                    execution_bar_type=execution_bar_type,
                    strategy_id="signal-execution-bar-observer-001",
                )
            )
        )
        engine.run()
    finally:
        engine.dispose()

    assert SignalExecutionBarObserver.events == [
        ("execution_bar", ts_1am_ns, False),
        ("signal", ts_1am_ns),
        ("execution_bar", ts_1am_1s_ns, True),
        ("action", ts_1am_1s_ns),
    ]


if __name__ == "__main__":
    test_quote_tick_sees_signal_on_next_second_after_signal_bar()
    test_one_second_execution_bar_sees_signal_after_signal_bar()
