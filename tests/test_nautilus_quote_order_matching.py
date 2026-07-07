from __future__ import annotations

from nautilus_trader.backtest.engine import BacktestEngine
from nautilus_trader.config import BacktestEngineConfig, LoggingConfig, StrategyConfig
from nautilus_trader.model.data import QuoteTick
from nautilus_trader.model.enums import AccountType, OmsType, OrderSide, OrderType, TimeInForce, TriggerType
from nautilus_trader.model.identifiers import Venue
from nautilus_trader.model.objects import Money
from nautilus_trader.test_kit.providers import TestInstrumentProvider
from nautilus_trader.trading.strategy import Strategy


class BracketConfig(StrategyConfig, frozen=True):
    instrument_id: object
    mode: str


class BracketBot(Strategy):
    fills: list[tuple[str, float, int, str]] = []

    def __init__(self, config: BracketConfig) -> None:
        super().__init__(config)
        self.submitted = False

    def on_start(self) -> None:
        self.subscribe_quote_ticks(self.config.instrument_id)

    def on_quote_tick(self, tick: QuoteTick) -> None:
        if self.submitted:
            return
        instrument = self.cache.instrument(self.config.instrument_id)
        order_list = self.order_factory.bracket(
            instrument_id=self.config.instrument_id,
            order_side=OrderSide.BUY,
            quantity=instrument.make_qty(1),
            entry_order_type=OrderType.MARKET,
            time_in_force=TimeInForce.GTC,
            tp_price=instrument.make_price(105),
            tp_post_only=False,
            sl_trigger_price=instrument.make_price(95),
            sl_trigger_type=TriggerType.BID_ASK,
            emulation_trigger=TriggerType.BID_ASK,
        )
        self.submit_order_list(order_list)
        self.submitted = True

    def on_order_filled(self, event) -> None:
        order = self.cache.order(event.client_order_id)
        tags = set(str(tag) for tag in (order.tags or [])) if order else set()
        if "ENTRY" in tags:
            role = "entry"
        elif "TAKE_PROFIT" in tags:
            role = "tp"
        elif "STOP_LOSS" in tags:
            role = "sl"
        else:
            role = "fill"
        self.fills.append((event.order_side.name, float(event.last_px), int(event.ts_event), role))


def run_bracket(mode: str) -> list[tuple[str, float, int, str]]:
    instrument = TestInstrumentProvider.btcusdt_binance()
    ts = 1_735_689_600_000_000_000
    quotes = [
        QuoteTick(
            instrument.id,
            instrument.make_price(100),
            instrument.make_price(102),
            instrument.make_qty(1),
            instrument.make_qty(1),
            ts,
            ts,
        )
    ]
    if mode == "tp":
        quotes.append(
            QuoteTick(
                instrument.id,
                instrument.make_price(106),
                instrument.make_price(108),
                instrument.make_qty(1),
                instrument.make_qty(1),
                ts + 1_000_000_000,
                ts + 1_000_000_000,
            )
        )
    else:
        quotes.append(
            QuoteTick(
                instrument.id,
                instrument.make_price(93),
                instrument.make_price(94),
                instrument.make_qty(1),
                instrument.make_qty(1),
                ts + 1_000_000_000,
                ts + 1_000_000_000,
            )
        )

    BracketBot.fills = []
    engine = BacktestEngine(BacktestEngineConfig(logging=LoggingConfig(bypass_logging=True), run_analysis=False))
    try:
        engine.add_venue(Venue("BINANCE"), OmsType.HEDGING, AccountType.MARGIN, [Money.from_str("10000 USDT")], use_position_ids=True)
        engine.add_instrument(instrument)
        engine.add_data(quotes)
        engine.add_strategy(BracketBot(BracketConfig(instrument_id=instrument.id, mode=mode, strategy_id=f"bracket-{mode}")))
        engine.run()
        return BracketBot.fills
    finally:
        engine.dispose()


def test_bracket_take_profit_fills_on_later_quote() -> None:
    assert run_bracket("tp") == [
        ("BUY", 102.0, 1_735_689_600_000_000_000, "entry"),
        ("SELL", 106.0, 1_735_689_601_000_000_000, "tp"),
    ]


def test_bracket_stop_loss_fills_on_later_quote() -> None:
    assert run_bracket("sl") == [
        ("BUY", 102.0, 1_735_689_600_000_000_000, "entry"),
        ("SELL", 93.0, 1_735_689_601_000_000_000, "sl"),
    ]


if __name__ == "__main__":
    test_bracket_take_profit_fills_on_later_quote()
    test_bracket_stop_loss_fills_on_later_quote()
