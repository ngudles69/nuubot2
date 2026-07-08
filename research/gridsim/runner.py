from __future__ import annotations

from dataclasses import dataclass, field

from nuubot.executors.grid.grid import GridExecutor, GridExecutorConfig, GridPlan

from .config import BotConfig, Event
from .executors import grid as grid_executor
from .ledger import Ledger
from .order import Order
from .signalers import emacross, manual


@dataclass(slots=True)
class GridRuntime:
    name: str
    title: str
    plan: GridPlan
    ledger: Ledger
    events: list[dict[str, object]] = field(default_factory=list)
    active: bool = False


@dataclass(slots=True)
class RunOutput:
    config: BotConfig
    plan: GridPlan
    ledger: Ledger
    events: list[dict[str, object]] = field(default_factory=list)
    second_plan: GridPlan | None = None
    second_ledger: Ledger | None = None
    second_events: list[dict[str, object]] = field(default_factory=list)
    signals: list[Event] = field(default_factory=list)
    signaler_rows: tuple[dict[str, object], ...] = ()

    def executors(self) -> list[GridRuntime]:
        rows = [GridRuntime("gridbot", "Executor 1", self.plan, self.ledger, self.events)]
        if self.second_plan is not None and self.second_ledger is not None:
            rows.append(GridRuntime("bot2", "Executor 2", self.second_plan, self.second_ledger, self.second_events))
        return rows


def validate_params(config: BotConfig) -> None:
    if config.raw["executor"]["executor_kind"] == grid_executor.KIND:
        grid_executor.validate_params(config.raw)
    if config.signaler.signal_kind == manual.KIND:
        manual.validate_params(config.raw)
    elif config.signaler.signal_kind == emacross.KIND:
        emacross.validate_params(config.raw)


class ManualGridRunner:
    def __init__(self, config: BotConfig) -> None:
        validate_params(config)
        self.config = config
        self.config.account.reserve(config.grid.investment * (2 if config.opp_executor else 1))
        self.primary = self.build_runtime("gridbot", "Executor 1", config.grid.side)
        self.secondary = self.build_runtime("bot2", "Executor 2", opposite_side(config.grid.side)) if config.opp_executor else None
        self.executors = [self.primary, *([self.secondary] if self.secondary is not None else [])]
        self.ledger = self.primary.ledger
        self.plan = self.primary.plan
        self.events = self.primary.events
        self.pending_signal: Event | None = None
        self.signals: list[Event] = []
        if config.signaler.signal_kind == emacross.KIND:
            signaler_data = emacross.load_data(config)
            self.signaler_rows = emacross.calc_data(config, signaler_data)
            emacross.validate_calc(self.signaler_rows)
            self.generated_signals = list(emacross.signals(self.signaler_rows))
        else:
            signaler_data = manual.load_data(config)
            self.signaler_rows = manual.calc_data(config, signaler_data)
            manual.validate_calc(self.signaler_rows)
            self.generated_signals = list(manual.signals(self.signaler_rows))
        self.used_signals: set[str] = set()
        self.last_exit_ts = -1

    def build_plan(self, side: str, entry_price: float | None = None) -> GridPlan:
        above_entry_pct = self.config.grid.sigdir_pct if side == "long" else self.config.grid.oppdir_pct
        below_entry_pct = self.config.grid.oppdir_pct if side == "long" else self.config.grid.sigdir_pct
        return GridExecutor(
            GridExecutorConfig(
                self.config.grid.investment,
                above_entry_pct,
                below_entry_pct,
                self.config.grid.levels,
                self.config.grid.reserve_pct,
            )
        ).start_plan(side, entry_price if entry_price is not None else self.config.grid.entry_price)

    def build_runtime(self, name: str, title: str, side: str) -> GridRuntime:
        return GridRuntime(name, title, self.build_plan(side), Ledger(self.config.account))

    def set_executor_sides(self, side: str) -> None:
        self.primary.plan = self.build_plan(side)
        if self.secondary is not None:
            self.secondary.plan = self.build_plan(opposite_side(side))
        self.plan = self.primary.plan

    def run(self) -> RunOutput:
        events = sorted((*self.config.events, *self.generated_signals), key=event_sort_key)
        for event in events:
            if event.kind == "signal":
                self.signals.append(event)
                if not any(executor.active for executor in self.executors) and event.ts > self.last_exit_ts:
                    self.pending_signal = event
            elif event.kind == "quote":
                self.on_quote(event)
        if any(executor.active for executor in self.executors):
            last_quote = next((event for event in reversed(events) if event.kind == "quote"), None)
            if last_quote is not None:
                self.exit_all(last_quote.ts, last_quote, "run_end")
        return RunOutput(
            self.config,
            self.primary.plan,
            self.primary.ledger,
            self.primary.events,
            self.secondary.plan if self.secondary is not None else None,
            self.secondary.ledger if self.secondary is not None else None,
            self.secondary.events if self.secondary is not None else [],
            self.signals,
            self.signaler_rows,
        )

    def on_quote(self, quote: Event) -> None:
        for executor in self.executors:
            self.match_one_limit(executor, quote.ts, quote.bid, quote.ask)
        reason = self.boundary_reason(self.primary, quote.bid, quote.ask)
        if reason:
            self.pending_signal = None
            self.exit_all(quote.ts, quote, reason)
            self.last_exit_ts = quote.ts
            return
        if self.pending_signal is None or any(executor.active for executor in self.executors):
            return
        signal = self.pending_signal
        signal_id = signal.signal_id or f"{signal.ts}:{signal.side}"
        if signal_id in self.used_signals or signal.ts >= quote.ts or signal.ts <= self.last_exit_ts:
            self.pending_signal = None
            return
        if signal.side in {"long", "short"}:
            self.set_executor_sides(signal.side)
            self.start_all(quote.ts, quote, signal, signal_id)
            self.used_signals.add(signal_id)
        self.pending_signal = None

    def start_all(self, ts: int, quote: Event, signal: Event, signal_id: str) -> None:
        for executor in self.executors:
            entry_price = quote.ask if executor.plan.side == "long" else quote.bid
            executor.plan = self.build_plan(executor.plan.side, entry_price)
            if executor is self.primary:
                self.plan = executor.plan
            self.start_grid(executor, ts, entry_price, signal, signal_id)

    def start_grid(self, executor: GridRuntime, ts: int, entry_price: float, signal: Event, signal_id: str) -> None:
        executor.active = True
        plan = executor.plan
        executor.events.append(
            {
                "kind": "executor_start",
                "ts": ts,
                "side": plan.side,
                "entry": entry_price,
                "lower": plan.lower,
                "upper": plan.upper,
                "levels": list(plan.levels),
                "signal_id": signal_id,
                "signal_ts": signal.ts,
                "crossover_bar_ts": signal.crossover_bar_ts,
                "signal_bar_ts": signal.signal_bar_ts or signal.ts,
            }
        )
        seeded: list[Order] = []
        if plan.side == "long":
            for level in range(max(plan.current_level, 1), len(plan.levels) - 1):
                seeded.append(self.place_entry(executor, level, entry_price, seeded=True))
            for level in range(1, max(plan.current_level, 1)):
                self.place_entry(executor, level, plan.levels[level], seeded=False)
        else:
            for level in range(1, min(plan.current_level, len(plan.levels) - 2) + 1):
                seeded.append(self.place_entry(executor, level, entry_price, seeded=True))
            for level in range(max(plan.current_level + 1, 1), len(plan.levels) - 1):
                self.place_entry(executor, level, plan.levels[level], seeded=False)
        for order in seeded:
            self.fill_order(executor, order, ts, entry_price, "taker")

    def place_entry(self, executor: GridRuntime, level: int, price: float, seeded: bool) -> Order:
        side = "buy" if executor.plan.side == "long" else "sell"
        qty = round(executor.plan.per_level_notional / price, 8)
        position_id = f"{executor.name}:{executor.plan.side}:level:{level}:cycle:{executor.ledger.next_order_id}"
        return executor.ledger.order(position_id, "entry", side, "market" if seeded else "limit", level, qty, price)

    def place_exit(self, executor: GridRuntime, position_id: str, level: int) -> None:
        position = executor.ledger.positions[position_id]
        price = executor.plan.levels[level + 1] if executor.plan.side == "long" else executor.plan.levels[level - 1]
        side = "sell" if executor.plan.side == "long" else "buy"
        executor.ledger.order(position_id, "grid_exit", side, "limit", level, abs(position.qty), price)

    def match_one_limit(self, executor: GridRuntime, ts: int, bid: float, ask: float) -> None:
        for order in list(executor.ledger.orders):
            if order.status != "open" or order.order_type != "limit":
                continue
            if order.side == "buy" and ask <= order.price:
                self.fill_order(executor, order, ts, order.price, "maker")
                return
            if order.side == "sell" and bid >= order.price:
                self.fill_order(executor, order, ts, order.price, "maker")
                return

    def fill_order(self, executor: GridRuntime, order: Order, ts: int, price: float, liquidity: str) -> None:
        executor.ledger.fill(order, ts, price, liquidity)
        if order.role == "entry":
            self.place_exit(executor, order.position_id, order.level)
        elif order.role == "grid_exit" and executor.active:
            self.place_entry(executor, order.level, executor.plan.levels[order.level], seeded=False)

    def boundary_reason(self, executor: GridRuntime, bid: float, ask: float) -> str:
        if not executor.active:
            return ""
        if executor.plan.side == "long":
            if bid >= executor.plan.upper:
                return "upper_bound"
            if bid <= executor.plan.lower:
                return "lower_bound"
        if executor.plan.side == "short":
            if ask >= executor.plan.upper:
                return "upper_bound"
            if ask <= executor.plan.lower:
                return "lower_bound"
        return ""

    def close_price(self, executor: GridRuntime, quote: Event) -> float:
        return quote.bid if executor.plan.side == "long" else quote.ask

    def exit_all(self, ts: int, quote: Event, reason: str) -> None:
        for executor in self.executors:
            self.exit_grid(executor, ts, self.close_price(executor, quote), reason)

    def exit_grid(self, executor: GridRuntime, ts: int, price: float, reason: str) -> None:
        if not executor.active:
            return
        executor.ledger.cancel_open_orders()
        for position in list(executor.ledger.open_positions()):
            side = "sell" if position.qty > 0 else "buy"
            order = executor.ledger.order(position.position_id, reason, side, "market", position.level, abs(position.qty), price)
            executor.ledger.fill(order, ts, price, "taker")
        executor.events.append({"kind": "executor_stop", "ts": ts, "side": executor.plan.side, "reason": reason, "lower": executor.plan.lower, "upper": executor.plan.upper})
        executor.active = False


def opposite_side(side: str) -> str:
    return "short" if side == "long" else "long"


def event_sort_key(event: Event) -> tuple[int, int]:
    return event.ts, 1 if event.kind == "signal" else 0
