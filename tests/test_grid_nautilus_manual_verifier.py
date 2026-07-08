from __future__ import annotations

from dataclasses import dataclass
import json
from typing import Any

from nautilus_trader.backtest.engine import BacktestEngine
from nautilus_trader.config import BacktestEngineConfig, LoggingConfig
from nautilus_trader.model.data import Bar, BarSpecification, BarType, QuoteTick
from nautilus_trader.model.enums import AccountType, AggregationSource, BarAggregation, OmsType, PriceType
from nautilus_trader.model.identifiers import Venue
from nautilus_trader.model.objects import Money
from nautilus_trader.test_kit.providers import TestInstrumentProvider

from nuubot.executors.grid.grid import GridExecutor, GridExecutorConfig
from nuubot.proof import GridProofBot, export_bot, grid_config
from nuubot.signalers.emacross.emacross import check as check_emacross


TAKER_FEE_RATE = 0.00018
MAKER_FEE_RATE = 0.00020


@dataclass
class ManualOrder:
    client_order_id: str
    position_id: str
    role: str
    side: str
    order_type: str
    level: int
    qty: float
    price: float
    open: bool = True


@dataclass
class ManualPosition:
    position_id: str
    side: str
    qty: float = 0.0
    cash: float = 0.0


class ManualGridRunner:
    def __init__(self, instrument: Any, rows: list[dict[str, Any]]) -> None:
        self.instrument = instrument
        self.rows_by_ts = {int(row["ts_ns"]): row for row in rows}
        self.executor = GridExecutor(GridExecutorConfig(investment=600, upper_pct=10, lower_pct=10, levels=6))
        self.pending_signal: dict[str, Any] | None = None
        self.used_signal_ids: set[str] = set()
        self.active_side = ""
        self.upper = 0.0
        self.lower = 0.0
        self.levels: list[float] = []
        self.order_seq = 0
        self.orders: list[ManualOrder] = []
        self.positions: dict[str, ManualPosition] = {}
        self.fills: list[dict[str, Any]] = []

    def on_bar(self, ts_ns: int) -> None:
        signal = check_emacross(self.rows_by_ts[ts_ns])
        if signal is not None:
            self.pending_signal = signal

    def on_quote(self, ts_ns: int, bid: float, ask: float) -> None:
        self.match_limits(ts_ns, bid, ask)
        reason = self.boundary_reason(bid, ask)
        if reason:
            self.exit_grid(ts_ns, bid if self.active_side == "long" else ask, reason)
            return
        if self.pending_signal is None:
            return
        signal_id = str(self.pending_signal["signal_id"])
        signal_ts_us = self.pending_signal.get("signal_ts_us")
        if signal_id in self.used_signal_ids or signal_ts_us is None or int(signal_ts_us) * 1000 >= ts_ns:
            return
        side = str(self.pending_signal["side"])
        if side in {"long", "short"} and not self.active_side:
            self.start_grid(ts_ns, side, ask if side == "long" else bid)
        self.used_signal_ids.add(signal_id)
        self.pending_signal = None

    def start_grid(self, ts_ns: int, side: str, entry_price: float) -> None:
        plan = self.executor.start_plan(side, entry_price)
        self.active_side = side
        self.upper = plan.upper
        self.lower = plan.lower
        self.levels = list(plan.levels)
        seeded_orders: list[ManualOrder] = []
        if side == "long":
            for level in range(max(plan.current_level, 1), len(self.levels) - 1):
                seeded_orders.append(self.place_entry(level, entry_price, plan.per_level_notional, seeded=True))
            for level in range(1, max(plan.current_level, 1)):
                self.place_entry(level, self.levels[level], plan.per_level_notional, seeded=False)
        else:
            for level in range(1, min(plan.current_level, len(self.levels) - 2) + 1):
                seeded_orders.append(self.place_entry(level, entry_price, plan.per_level_notional, seeded=True))
            for level in range(max(plan.current_level + 1, 1), len(self.levels) - 1):
                self.place_entry(level, self.levels[level], plan.per_level_notional, seeded=False)
        for order in seeded_orders:
            self.fill_order(ts_ns, order, entry_price, TAKER_FEE_RATE)

    def place_entry(self, level: int, price: float, notional: float, seeded: bool) -> ManualOrder:
        self.order_seq += 1
        qty = float(self.instrument.make_qty(notional / price))
        position_id = f"gridbot:{self.active_side}:level:{level}:cycle:{self.order_seq}"
        order = ManualOrder(
            client_order_id=f"gridbot-{self.order_seq}-L{level}-entry",
            position_id=position_id,
            role="entry",
            side="buy" if self.active_side == "long" else "sell",
            order_type="market" if seeded else "limit",
            level=level,
            qty=qty,
            price=price,
        )
        self.orders.append(order)
        return order

    def place_exit(self, ts_ns: int, level: int, position_id: str) -> None:
        self.order_seq += 1
        price = self.levels[level + 1] if self.active_side == "long" else self.levels[level - 1]
        position = self.positions[position_id]
        self.orders.append(
            ManualOrder(
                client_order_id=f"gridbot-{self.order_seq}-L{level}-exit",
                position_id=position_id,
                role="grid_exit",
                side="sell" if self.active_side == "long" else "buy",
                order_type="limit",
                level=level,
                qty=position.qty,
                price=price,
            )
        )

    def match_limits(self, ts_ns: int, bid: float, ask: float) -> None:
        for order in list(self.orders):
            if not order.open or order.order_type != "limit":
                continue
            if order.side == "buy" and ask <= order.price:
                self.fill_order(ts_ns, order, order.price, MAKER_FEE_RATE)
                return
            elif order.side == "sell" and bid >= order.price:
                self.fill_order(ts_ns, order, order.price, MAKER_FEE_RATE)
                return

    def fill_order(self, ts_ns: int, order: ManualOrder, price: float, fee_rate: float) -> None:
        order.open = False
        fee = order.qty * price * fee_rate
        position = self.positions.setdefault(order.position_id, ManualPosition(order.position_id, self.active_side))
        if order.side == "buy":
            position.qty += order.qty
            position.cash -= order.qty * price + fee
        else:
            position.qty -= order.qty
            position.cash += order.qty * price - fee
        self.fills.append(
            {
                "client_order_id": order.client_order_id,
                "position_id": order.position_id,
                "side": order.side,
                "last_qty": round(order.qty, 8),
                "last_px": round(price, 8),
                "commission": round(fee, 8),
                "ts_event": ts_ns,
            }
        )
        if order.role == "entry":
            self.place_exit(ts_ns, order.level, order.position_id)
        elif order.role == "grid_exit" and self.active_side:
            self.place_entry(order.level, self.levels[order.level], self.executor.config.investment / (self.executor.config.levels - 2), seeded=False)

    def boundary_reason(self, bid: float, ask: float) -> str:
        if self.active_side == "long":
            if bid >= self.upper:
                return "upper_bound"
            if bid <= self.lower:
                return "lower_bound"
        if self.active_side == "short":
            if ask >= self.upper:
                return "upper_bound"
            if ask <= self.lower:
                return "lower_bound"
        return ""

    def exit_grid(self, ts_ns: int, price: float, reason: str) -> None:
        for order in self.orders:
            if order.open:
                order.open = False
        for position in list(self.positions.values()):
            if round(position.qty, 8) == 0:
                continue
            self.order_seq += 1
            qty = abs(position.qty)
            side = "sell" if position.qty > 0 else "buy"
            order = ManualOrder(
                client_order_id=f"gridbot-{self.order_seq}-{reason}",
                position_id=position.position_id,
                role=reason,
                side=side,
                order_type="market",
                level=-1,
                qty=qty,
                price=price,
            )
            self.orders.append(order)
            self.fill_order(ts_ns, order, price, TAKER_FEE_RATE)
        self.active_side = ""

    def closed_pnl_by_position(self) -> dict[str, float]:
        return {key: round(value.cash, 8) for key, value in self.positions.items() if round(value.qty, 8) == 0}


def test_grid_nautilus_matches_manual_verifier_for_long_short_and_boundary_exits() -> None:
    instrument = TestInstrumentProvider.btcusdt_perp_binance()
    bar_type = BarType(
        instrument.id,
        BarSpecification(1, BarAggregation.HOUR, PriceType.LAST),
        AggregationSource.EXTERNAL,
    )
    ts = 1_735_689_600_000_000_000
    hour = 3_600_000_000_000
    rows, bars = signal_bars(instrument, bar_type, ts, hour)
    quotes = quote_ticks(instrument, ts, hour)

    nautilus = run_nautilus_grid(instrument, bar_type, rows, bars, quotes)
    manual = run_manual_grid(instrument, rows, bars, quotes)

    assert fill_signature(nautilus["fills"]) == fill_signature(manual.fills)
    pnls = position_pnl(nautilus["positions"])
    assert pnls == manual.closed_pnl_by_position()
    assert set(pnls) == {
        "gridbot:long:level:1:cycle:4",
        "gridbot:long:level:2:cycle:1",
        "gridbot:long:level:3:cycle:2",
        "gridbot:long:level:4:cycle:3",
        "gridbot:short:level:1:cycle:13",
        "gridbot:short:level:2:cycle:14",
        "gridbot:short:level:3:cycle:15",
    }
    assert round(sum(pnls.values()), 8) == -104.1010017
    assert order_summary(nautilus["orders"]) == {
        "accepted": 0,
        "canceled": 8,
        "filled": 14,
        "entry_orders": 8,
        "grid_exit_orders": 7,
        "boundary_orders": 7,
        "reduce_only_exits": 14,
    }
    assert filled_entry_sides(nautilus["orders"]) == {
        ("gridbot:long:level:1:cycle:4", "buy", "limit"),
        ("gridbot:long:level:2:cycle:1", "buy", "market"),
        ("gridbot:long:level:3:cycle:2", "buy", "market"),
        ("gridbot:long:level:4:cycle:3", "buy", "market"),
        ("gridbot:short:level:1:cycle:13", "sell", "market"),
        ("gridbot:short:level:2:cycle:14", "sell", "market"),
        ("gridbot:short:level:3:cycle:15", "sell", "limit"),
    }
    assert nautilus["stats"]["positions"] == 7
    assert nautilus["stats"]["closed_positions"] == 7
    assert nautilus["stats"]["bots"] == 2
    assert nautilus["stats"]["botruns"] == 2
    assert len(nautilus["botruns"]) == 2
    assert [row["kind"] for row in nautilus["events"]] == [
        "executor_start",
        "executor_stop",
        "executor_start",
        "executor_stop",
    ]


def test_grid_does_not_reenter_from_signal_created_before_boundary_exit() -> None:
    instrument = TestInstrumentProvider.btcusdt_perp_binance()
    bar_type = BarType(
        instrument.id,
        BarSpecification(1, BarAggregation.HOUR, PriceType.LAST),
        AggregationSource.EXTERNAL,
    )
    ts = 1_735_689_600_000_000_000
    hour = 3_600_000_000_000
    rows, bars = signal_bars_from(instrument, bar_type, ts, hour, ("long", "short", ""))
    quotes = [
        quote_tick(instrument, ts + 1_000_000_000, 100, 100),
        quote_tick(instrument, ts + hour + 1_000_000_000, 89, 89),
        quote_tick(instrument, ts + hour + 2_000_000_000, 100, 100),
    ]

    nautilus = run_nautilus_grid(instrument, bar_type, rows, bars, quotes)

    assert not any(":short:" in row["position_id"] for row in nautilus["positions"])
    assert [row["kind"] for row in nautilus["events"]] == ["executor_start", "executor_stop"]
    assert {row["position_id"] for row in nautilus["positions"]} == {
        "gridbot:long:level:1:cycle:4",
        "gridbot:long:level:2:cycle:1",
        "gridbot:long:level:3:cycle:2",
        "gridbot:long:level:4:cycle:3",
    }


def test_grid_replaces_entry_after_grid_exit_fill() -> None:
    instrument = TestInstrumentProvider.btcusdt_perp_binance()
    bar_type = BarType(
        instrument.id,
        BarSpecification(1, BarAggregation.HOUR, PriceType.LAST),
        AggregationSource.EXTERNAL,
    )
    ts = 1_735_689_600_000_000_000
    hour = 3_600_000_000_000
    rows, bars = signal_bars_from(instrument, bar_type, ts, hour, ("long", ""))
    quotes = [
        quote_tick(instrument, ts + 1_000_000_000, 100, 100),
        quote_tick(instrument, ts + 2_000_000_000, 103, 103),
        quote_tick(instrument, ts + 3_000_000_000, 98, 98),
        quote_tick(instrument, ts + 4_000_000_000, 103, 103),
    ]

    nautilus = run_nautilus_grid(instrument, bar_type, rows, bars, quotes)
    manual = run_manual_grid(instrument, rows, bars, quotes)

    assert fill_signature(nautilus["fills"]) == fill_signature(manual.fills)
    assert [row["side"] for row in nautilus["fills"] if ":level:2:" in row["position_id"]] == ["buy", "sell", "buy", "sell"]
    assert sum(1 for row in nautilus["fills"] if row["client_order_id"].endswith("L2-entry")) == 2


def signal_bars(instrument: Any, bar_type: BarType, ts: int, hour: int) -> tuple[list[dict[str, Any]], list[Bar]]:
    return signal_bars_from(instrument, bar_type, ts, hour, ("long", "", "short", ""))


def signal_bars_from(instrument: Any, bar_type: BarType, ts: int, hour: int, signals: tuple[str, ...]) -> tuple[list[dict[str, Any]], list[Bar]]:
    rows: list[dict[str, Any]] = []
    bars: list[Bar] = []
    for index, signal in enumerate(signals):
        current_ts = ts + index * hour
        rows.append(
            {
                "open_time_us": (current_ts - hour) // 1000,
                "close_time_us": (current_ts // 1000) - 1,
                "event_ts_us": current_ts // 1000,
                "ts_ns": current_ts,
                "open": 100.0,
                "high": 100.0,
                "low": 100.0,
                "close": 100.0,
                "volume": 1.0,
                "signal": signal,
                "signal_id": f"sig:{index}:{signal}" if signal else "",
                "atr_regime": 1.0,
                "ema_fast": 0.0,
                "ema_slow": 0.0,
                "ema_regime": 0.0,
            }
        )
        bars.append(
            Bar(
                bar_type,
                instrument.make_price(100),
                instrument.make_price(100),
                instrument.make_price(100),
                instrument.make_price(100),
                instrument.make_qty(1),
                current_ts,
                current_ts,
            )
        )
    return rows, bars


def quote_ticks(instrument: Any, ts: int, hour: int) -> list[QuoteTick]:
    return [
        quote_tick(instrument, ts, 99, 101),
        quote_tick(instrument, ts + 1_000_000_000, 100, 100),
        quote_tick(instrument, ts + 2_000_000_000, 89, 89),
        quote_tick(instrument, ts + 2 * hour, 99, 101),
        quote_tick(instrument, ts + 2 * hour + 1_000_000_000, 100, 100),
        quote_tick(instrument, ts + 2 * hour + 2_000_000_000, 111, 111),
    ]


def quote_tick(instrument: Any, ts: int, bid: float, ask: float) -> QuoteTick:
    return QuoteTick(
        instrument.id,
        instrument.make_price(bid),
        instrument.make_price(ask),
        instrument.make_qty(100),
        instrument.make_qty(100),
        ts,
        ts,
    )


def run_nautilus_grid(instrument: Any, bar_type: BarType, rows: list[dict[str, Any]], bars: list[Bar], quotes: list[QuoteTick]) -> dict[str, Any]:
    engine = BacktestEngine(BacktestEngineConfig(logging=LoggingConfig(bypass_logging=True), run_analysis=True))
    try:
        engine.add_venue(
            Venue("BINANCE"),
            OmsType.HEDGING,
            AccountType.MARGIN,
            [Money.from_str("10000 USDT")],
            use_position_ids=True,
            bar_execution=False,
            trade_execution=False,
        )
        engine.add_instrument(instrument)
        engine.add_data(sorted([*bars, *quotes], key=lambda item: int(item.ts_event)))
        strategy = GridProofBot(
            grid_config(
                bar_type,
                instrument.id,
                tuple(rows),
                {"investment": 600, "upper_pct": 10, "lower_pct": 10, "levels": 6},
            )
        )
        engine.add_strategy(strategy)
        engine.run()
        return export_bot("gridbot", engine, strategy.events)
    finally:
        engine.dispose()


def run_manual_grid(instrument: Any, rows: list[dict[str, Any]], bars: list[Bar], quotes: list[QuoteTick]) -> ManualGridRunner:
    runner = ManualGridRunner(instrument, rows)
    for event in sorted([*bars, *quotes], key=lambda item: int(item.ts_event)):
        if isinstance(event, QuoteTick):
            runner.on_quote(int(event.ts_event), float(event.bid_price), float(event.ask_price))
        else:
            runner.on_bar(int(event.ts_event))
    return runner


def fill_signature(rows: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
    return sorted(
        (
            row["position_id"],
            row["side"],
            round(float(row["last_qty"]), 8),
            round(float(row["last_px"]), 8),
            round(float(row["commission"]), 8),
            int(row["ts_event"]),
        )
        for row in rows
    )


def position_pnl(rows: list[dict[str, Any]]) -> dict[str, float]:
    return {row["position_id"]: round(float(row["realized_pnl"]), 8) for row in rows if row["status"] == "closed"}


def order_summary(rows: list[dict[str, Any]]) -> dict[str, int]:
    statuses = {"accepted": 0, "canceled": 0, "filled": 0}
    entry_orders = 0
    grid_exit_orders = 0
    boundary_orders = 0
    reduce_only_exits = 0
    for row in rows:
        statuses[row["status"]] = statuses.get(row["status"], 0) + 1
        tags = set(json.loads(row["tags_json"]))
        if "role:entry" in tags:
            entry_orders += 1
        elif "role:grid_exit" in tags:
            grid_exit_orders += 1
            reduce_only_exits += 1
        elif "role:lower_bound" in tags or "role:upper_bound" in tags:
            boundary_orders += 1
            reduce_only_exits += 1
    return {
        "accepted": statuses["accepted"],
        "canceled": statuses["canceled"],
        "filled": statuses["filled"],
        "entry_orders": entry_orders,
        "grid_exit_orders": grid_exit_orders,
        "boundary_orders": boundary_orders,
        "reduce_only_exits": reduce_only_exits,
    }


def filled_entry_sides(rows: list[dict[str, Any]]) -> set[tuple[str, str, str]]:
    output = set()
    for row in rows:
        tags = set(json.loads(row["tags_json"]))
        if row["status"] == "filled" and "role:entry" in tags:
            output.add((row["position_id"], row["side"], row["type"]))
    return output


if __name__ == "__main__":
    test_grid_nautilus_matches_manual_verifier_for_long_short_and_boundary_exits()
    test_grid_does_not_reenter_from_signal_created_before_boundary_exit()
