from __future__ import annotations

from dataclasses import dataclass, field

from nuubot.executors.grid.grid import GridExecutor, GridExecutorConfig, GridPlan

from .config import BotConfig, Event
from .ledger import Ledger
from .order import Order


@dataclass(slots=True)
class RunOutput:
    config: BotConfig
    plan: GridPlan
    ledger: Ledger
    events: list[dict[str, object]] = field(default_factory=list)


class ManualGridRunner:
    def __init__(self, config: BotConfig) -> None:
        self.config = config
        self.config.account.reserve(config.grid.investment)
        self.ledger = Ledger(config.account)
        self.plan = GridExecutor(
            GridExecutorConfig(
                investment=config.grid.investment,
                upper_pct=config.grid.upper_pct,
                lower_pct=config.grid.lower_pct,
                levels=config.grid.levels,
                reserve_pct=config.grid.reserve_pct,
            )
        ).start_plan(config.grid.side, config.grid.entry_price)
        self.pending_signal: Event | None = None
        self.used_signals: set[str] = set()
        self.last_exit_ts = -1
        self.active = False
        self.events: list[dict[str, object]] = []

    def run(self) -> RunOutput:
        for event in sorted(self.config.events, key=lambda item: item.ts):
            if event.kind == "signal":
                self.pending_signal = event
            elif event.kind == "quote":
                self.on_quote(event)
        if self.active:
            last_quote = next((event for event in reversed(sorted(self.config.events, key=lambda item: item.ts)) if event.kind == "quote"), None)
            if last_quote is not None:
                self.exit_grid(last_quote.ts, self.close_price(last_quote), "run_end")
        return RunOutput(self.config, self.plan, self.ledger, self.events)

    def on_quote(self, quote: Event) -> None:
        self.match_one_limit(quote.ts, quote.bid, quote.ask)
        reason = self.boundary_reason(quote.bid, quote.ask)
        if reason:
            self.pending_signal = None
            self.exit_grid(quote.ts, self.close_price(quote), reason)
            self.last_exit_ts = quote.ts
            return
        if self.pending_signal is None or self.active:
            return
        signal = self.pending_signal
        if signal.signal_id in self.used_signals or signal.ts >= quote.ts or signal.ts <= self.last_exit_ts:
            self.pending_signal = None
            return
        if signal.side == self.plan.side:
            self.start_grid(quote.ts, quote.ask if self.plan.side == "long" else quote.bid)
            self.used_signals.add(signal.signal_id)
        self.pending_signal = None

    def start_grid(self, ts: int, entry_price: float) -> None:
        self.active = True
        self.events.append({"kind": "executor_start", "ts": ts, "side": self.plan.side, "entry": entry_price, "lower": self.plan.lower, "upper": self.plan.upper, "levels": list(self.plan.levels)})
        seeded: list[Order] = []
        if self.plan.side == "long":
            for level in range(max(self.plan.current_level, 1), len(self.plan.levels) - 1):
                seeded.append(self.place_entry(level, entry_price, seeded=True))
            for level in range(1, max(self.plan.current_level, 1)):
                self.place_entry(level, self.plan.levels[level], seeded=False)
        else:
            for level in range(1, min(self.plan.current_level, len(self.plan.levels) - 2) + 1):
                seeded.append(self.place_entry(level, entry_price, seeded=True))
            for level in range(max(self.plan.current_level + 1, 1), len(self.plan.levels) - 1):
                self.place_entry(level, self.plan.levels[level], seeded=False)
        for order in seeded:
            self.fill_order(order, ts, entry_price, "taker")

    def place_entry(self, level: int, price: float, seeded: bool) -> Order:
        side = "buy" if self.plan.side == "long" else "sell"
        qty = round(self.plan.per_level_notional / price, 8)
        position_id = f"gridbot:{self.plan.side}:level:{level}:cycle:{self.ledger.next_order_id}"
        return self.ledger.order(position_id, "entry", side, "market" if seeded else "limit", level, qty, price)

    def place_exit(self, position_id: str, level: int) -> None:
        position = self.ledger.positions[position_id]
        price = self.plan.levels[level + 1] if self.plan.side == "long" else self.plan.levels[level - 1]
        side = "sell" if self.plan.side == "long" else "buy"
        self.ledger.order(position_id, "grid_exit", side, "limit", level, abs(position.qty), price)

    def match_one_limit(self, ts: int, bid: float, ask: float) -> None:
        for order in list(self.ledger.orders):
            if order.status != "open" or order.order_type != "limit":
                continue
            if order.side == "buy" and ask <= order.price:
                self.fill_order(order, ts, order.price, "maker")
                return
            if order.side == "sell" and bid >= order.price:
                self.fill_order(order, ts, order.price, "maker")
                return

    def fill_order(self, order: Order, ts: int, price: float, liquidity: str) -> None:
        self.ledger.fill(order, ts, price, liquidity)
        if order.role == "entry":
            self.place_exit(order.position_id, order.level)
        elif order.role == "grid_exit" and self.active:
            self.place_entry(order.level, self.plan.levels[order.level], seeded=False)

    def boundary_reason(self, bid: float, ask: float) -> str:
        if not self.active:
            return ""
        if self.plan.side == "long":
            if bid >= self.plan.upper:
                return "upper_bound"
            if bid <= self.plan.lower:
                return "lower_bound"
        if self.plan.side == "short":
            if ask >= self.plan.upper:
                return "upper_bound"
            if ask <= self.plan.lower:
                return "lower_bound"
        return ""

    def close_price(self, quote: Event) -> float:
        return quote.bid if self.plan.side == "long" else quote.ask

    def exit_grid(self, ts: int, price: float, reason: str) -> None:
        if not self.active:
            return
        self.ledger.cancel_open_orders()
        for position in list(self.ledger.open_positions()):
            side = "sell" if position.qty > 0 else "buy"
            order = self.ledger.order(position.position_id, reason, side, "market", position.level, abs(position.qty), price)
            self.ledger.fill(order, ts, price, "taker")
        self.events.append({"kind": "executor_stop", "ts": ts, "side": self.plan.side, "reason": reason, "lower": self.plan.lower, "upper": self.plan.upper})
        self.active = False
