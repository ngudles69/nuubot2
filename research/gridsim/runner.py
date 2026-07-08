from __future__ import annotations

from dataclasses import dataclass, field

from nuubot.executors.grid.grid import GridExecutor, GridExecutorConfig, GridPlan

from .config import BotConfig, Event, executor_investment, executor_side, require_grid_config
from .executors import grid as grid_executor
from .executors import pbot as pbot_executor
from .ledger import Ledger
from .order import Order
from .signalers import emacross, manual


@dataclass(slots=True)
class ExecutorRuntime:
    name: str
    title: str
    plan: object
    ledger: Ledger
    events: list[dict[str, object]] = field(default_factory=list)
    active: bool = False
    state: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class PbotPlan:
    side: str
    entry_price: float
    lower: float
    upper: float
    levels: list[float]
    per_level_notional: float
    current_level: int = 1


@dataclass(slots=True)
class RunOutput:
    config: BotConfig
    plan: object
    ledger: Ledger
    events: list[dict[str, object]] = field(default_factory=list)
    second_plan: object | None = None
    second_ledger: Ledger | None = None
    second_events: list[dict[str, object]] = field(default_factory=list)
    signals: list[Event] = field(default_factory=list)
    signaler_rows: tuple[dict[str, object], ...] = ()

    def executors(self) -> list[ExecutorRuntime]:
        primary_name = "pbot" if self.config.raw["executor"]["executor_kind"] == pbot_executor.KIND else "gridbot"
        rows = [ExecutorRuntime(primary_name, "Executor 1", self.plan, self.ledger, self.events)]
        if self.second_plan is not None and self.second_ledger is not None:
            rows.append(ExecutorRuntime("bot2", "Executor 2", self.second_plan, self.second_ledger, self.second_events))
        return rows


def validate_params(config: BotConfig) -> None:
    if config.raw["executor"]["executor_kind"] == grid_executor.KIND:
        grid_executor.validate_params(config.raw)
    elif config.raw["executor"]["executor_kind"] == pbot_executor.KIND:
        pbot_executor.validate_params(config.raw)
    if config.signaler.signal_kind == manual.KIND:
        manual.validate_params(config.raw)
    elif config.signaler.signal_kind == emacross.KIND:
        emacross.validate_params(config.raw)


class ManualGridRunner:
    def __init__(self, config: BotConfig) -> None:
        validate_params(config)
        self.config = config
        self.executor_kind = str(config.raw["executor"]["executor_kind"])
        self.config.account.reserve(executor_investment(config) * (2 if config.opp_executor else 1))
        side = executor_side(config)
        primary_name = "pbot" if self.executor_kind == pbot_executor.KIND else "gridbot"
        self.primary = self.build_runtime(primary_name, "Executor 1", side)
        self.secondary = self.build_runtime("bot2", "Executor 2", opposite_side(side)) if config.opp_executor else None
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
        grid = require_grid_config(self.config)
        above_entry_pct = grid.sigdir_pct if side == "long" else grid.oppdir_pct
        below_entry_pct = grid.oppdir_pct if side == "long" else grid.sigdir_pct
        return GridExecutor(
            GridExecutorConfig(
                grid.investment,
                above_entry_pct,
                below_entry_pct,
                grid.levels,
                grid.reserve_pct,
            )
        ).start_plan(side, entry_price if entry_price is not None else grid.entry_price)

    def build_runtime(self, name: str, title: str, side: str) -> ExecutorRuntime:
        if self.executor_kind == pbot_executor.KIND:
            return ExecutorRuntime("pbot", title, self.build_pbot_plan(side), Ledger(self.config.account))
        return ExecutorRuntime(name, title, self.build_plan(side), Ledger(self.config.account))

    def build_pbot_plan(self, side: str, entry_price: float | None = None) -> PbotPlan:
        cfg = self.require_pbot()
        entry = entry_price if entry_price is not None else cfg.entry_price
        one_r = entry * cfg.stop_loss_pct / 100
        if side == "long":
            stop = entry - one_r
            adds = [entry + one_r * value for value in cfg.add_r_multiples]
        else:
            stop = entry + one_r
            adds = [entry - one_r * value for value in cfg.add_r_multiples]
        levels = sorted([stop, entry, *adds])
        return PbotPlan(side, entry, min(levels), max(levels), levels, cfg.investment / max(1, 1 + len(adds)))

    def require_pbot(self):
        if self.config.pbot is None:
            raise RuntimeError("missing pbot config")
        return self.config.pbot

    def set_executor_sides(self, side: str) -> None:
        self.primary.plan = self.build_pbot_plan(side) if self.executor_kind == pbot_executor.KIND else self.build_plan(side)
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
        if self.executor_kind == pbot_executor.KIND:
            self.on_quote_pbot(quote)
            return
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
        if self.executor_kind == pbot_executor.KIND:
            entry_price = quote.ask if self.primary.plan.side == "long" else quote.bid
            self.primary.plan = self.build_pbot_plan(self.primary.plan.side, entry_price)
            self.plan = self.primary.plan
            self.start_pbot(self.primary, ts, entry_price, signal, signal_id)
            return
        for executor in self.executors:
            entry_price = quote.ask if executor.plan.side == "long" else quote.bid
            executor.plan = self.build_plan(executor.plan.side, entry_price)
            if executor is self.primary:
                self.plan = executor.plan
            self.start_grid(executor, ts, entry_price, signal, signal_id)

    def start_grid(self, executor: ExecutorRuntime, ts: int, entry_price: float, signal: Event, signal_id: str) -> None:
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

    def on_quote_pbot(self, quote: Event) -> None:
        executor = self.primary
        if executor.active:
            self.manage_pbot(executor, quote)
            if not executor.active:
                return
        if self.pending_signal is None or executor.active:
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

    def start_pbot(self, executor: ExecutorRuntime, ts: int, entry_price: float, signal: Event, signal_id: str) -> None:
        cfg = self.require_pbot()
        executor.active = True
        plan = executor.plan
        one_r = abs(entry_price - (entry_price * (1 - cfg.stop_loss_pct / 100) if plan.side == "long" else entry_price * (1 + cfg.stop_loss_pct / 100)))
        risk_cash = self.config.account.starting_equity * cfg.risk_pct / 100
        initial_qty = risk_cash / one_r
        stop_price = entry_price - one_r if plan.side == "long" else entry_price + one_r
        add_prices = [entry_price + one_r * value if plan.side == "long" else entry_price - one_r * value for value in cfg.add_r_multiples]
        planned_notional_per_initial_qty = entry_price + sum(price * multiplier for price, multiplier in zip(add_prices, cfg.add_size_multipliers, strict=True))
        max_qty = cfg.investment / planned_notional_per_initial_qty
        initial_qty = round(min(initial_qty, max_qty), 8)
        executor.state = {
            "entry_price": entry_price,
            "one_r": one_r,
            "initial_qty": initial_qty,
            "stop_price": stop_price,
            "add_prices": add_prices,
            "add_count": 0,
        }
        executor.events.append(
            {
                "kind": "executor_start",
                "ts": ts,
                "side": plan.side,
                "entry": entry_price,
                "lower": plan.lower,
                "upper": plan.upper,
                "levels": list(plan.levels),
                "stop_price": stop_price,
                "add_prices": add_prices,
                "signal_id": signal_id,
                "signal_ts": signal.ts,
                "crossover_bar_ts": signal.crossover_bar_ts,
                "signal_bar_ts": signal.signal_bar_ts or signal.ts,
            }
        )
        order = self.place_pbot_entry(executor, 0, initial_qty, entry_price)
        self.fill_order(executor, order, ts, entry_price, "taker")

    def manage_pbot(self, executor: ExecutorRuntime, quote: Event) -> None:
        side = executor.plan.side
        stop_price = float(executor.state["stop_price"])
        if side == "long" and quote.bid <= stop_price:
            self.exit_pbot(executor, quote.ts, stop_price, "stop")
            self.last_exit_ts = quote.ts
            return
        if side == "short" and quote.ask >= stop_price:
            self.exit_pbot(executor, quote.ts, stop_price, "stop")
            self.last_exit_ts = quote.ts
            return
        self.try_pbot_add(executor, quote)
        self.trail_pbot_stop(executor, quote)

    def try_pbot_add(self, executor: ExecutorRuntime, quote: Event) -> None:
        cfg = self.require_pbot()
        add_count = int(executor.state["add_count"])
        add_prices = list(executor.state["add_prices"])
        if add_count >= len(add_prices):
            return
        side = executor.plan.side
        trigger = float(add_prices[add_count])
        reached = quote.bid >= trigger if side == "long" else quote.ask <= trigger
        if not reached:
            return
        price = quote.ask if side == "long" else quote.bid
        qty = round(float(executor.state["initial_qty"]) * cfg.add_size_multipliers[add_count], 8)
        if side == "long":
            stop_price = self.pbot_stop_after_add(executor, add_count, qty, price)
            if stop_price > quote.bid:
                return
        else:
            stop_price = self.pbot_stop_after_add(executor, add_count, qty, price)
            if stop_price < quote.ask:
                return
        order = self.place_pbot_entry(executor, add_count + 1, qty, price)
        self.fill_order(executor, order, quote.ts, price, "taker")
        executor.state["stop_price"] = stop_price
        executor.state["add_count"] = add_count + 1
        executor.events.append({"kind": "pbot_add", "ts": quote.ts, "side": side, "price": price, "qty": qty, "stop_price": executor.state["stop_price"], "add_count": add_count + 1})

    def pbot_stop_after_add(self, executor: ExecutorRuntime, add_count: int, qty: float, price: float) -> float:
        stop = self.pbot_break_even_stop(executor, qty, price)
        add_prices = list(executor.state["add_prices"])
        if add_count > 0:
            previous_trigger = float(add_prices[add_count - 1])
            if executor.plan.side == "long":
                stop = max(stop, previous_trigger)
            else:
                stop = min(stop, previous_trigger)
        current_stop = float(executor.state["stop_price"])
        return max(current_stop, stop) if executor.plan.side == "long" else min(current_stop, stop)

    def pbot_break_even_stop(self, executor: ExecutorRuntime, add_qty: float, add_price: float) -> float:
        account = self.config.account
        slip = account.slippage_pct / 100
        taker_fee = account.taker_fee_pct / 100
        cash = 0.0
        qty = 0.0
        for position in executor.ledger.open_positions():
            cash += position.cash
            qty += abs(position.qty)
        if executor.plan.side == "long":
            fill_price = account.fill_price("buy", add_price)
            cash -= add_qty * fill_price + account.fee(add_qty * fill_price, "taker")
            qty += add_qty
            return cash * -1 / (qty * (1 - slip) * (1 - taker_fee))
        fill_price = account.fill_price("sell", add_price)
        cash += add_qty * fill_price - account.fee(add_qty * fill_price, "taker")
        qty += add_qty
        return cash / (qty * (1 + slip) * (1 + taker_fee))

    def trail_pbot_stop(self, executor: ExecutorRuntime, quote: Event) -> None:
        cfg = self.require_pbot()
        if int(executor.state["add_count"]) < len(cfg.add_r_multiples):
            return
        one_r = float(executor.state["one_r"])
        if executor.plan.side == "long":
            executor.state["stop_price"] = max(float(executor.state["stop_price"]), quote.bid - cfg.trail_r_multiple * one_r)
        else:
            executor.state["stop_price"] = min(float(executor.state["stop_price"]), quote.ask + cfg.trail_r_multiple * one_r)

    def place_pbot_entry(self, executor: ExecutorRuntime, add_index: int, qty: float, price: float) -> Order:
        side = "buy" if executor.plan.side == "long" else "sell"
        position_id = f"{executor.name}:{executor.plan.side}:add:{add_index}:cycle:{executor.ledger.next_order_id}"
        return executor.ledger.order(position_id, "entry", side, "market", add_index, qty, price)

    def exit_pbot(self, executor: ExecutorRuntime, ts: int, price: float, reason: str) -> None:
        if not executor.active:
            return
        executor.ledger.cancel_open_orders()
        for position in list(executor.ledger.open_positions()):
            side = "sell" if position.qty > 0 else "buy"
            order = executor.ledger.order(position.position_id, reason, side, "market", position.level, abs(position.qty), price)
            executor.ledger.fill(order, ts, price, "taker")
        executor.events.append({"kind": "executor_stop", "ts": ts, "side": executor.plan.side, "reason": reason, "lower": executor.plan.lower, "upper": executor.plan.upper, "stop_price": executor.state.get("stop_price")})
        executor.active = False

    def place_entry(self, executor: ExecutorRuntime, level: int, price: float, seeded: bool) -> Order:
        side = "buy" if executor.plan.side == "long" else "sell"
        qty = round(executor.plan.per_level_notional / price, 8)
        position_id = f"{executor.name}:{executor.plan.side}:level:{level}:cycle:{executor.ledger.next_order_id}"
        return executor.ledger.order(position_id, "entry", side, "market" if seeded else "limit", level, qty, price)

    def place_exit(self, executor: ExecutorRuntime, position_id: str, level: int) -> None:
        position = executor.ledger.positions[position_id]
        price = executor.plan.levels[level + 1] if executor.plan.side == "long" else executor.plan.levels[level - 1]
        side = "sell" if executor.plan.side == "long" else "buy"
        executor.ledger.order(position_id, "grid_exit", side, "limit", level, abs(position.qty), price)

    def match_one_limit(self, executor: ExecutorRuntime, ts: int, bid: float, ask: float) -> None:
        for order in list(executor.ledger.orders):
            if order.status != "open" or order.order_type != "limit":
                continue
            if order.side == "buy" and ask <= order.price:
                self.fill_order(executor, order, ts, order.price, "maker")
                return
            if order.side == "sell" and bid >= order.price:
                self.fill_order(executor, order, ts, order.price, "maker")
                return

    def fill_order(self, executor: ExecutorRuntime, order: Order, ts: int, price: float, liquidity: str) -> None:
        executor.ledger.fill(order, ts, price, liquidity)
        if executor.name == "pbot":
            return
        if order.role == "entry":
            self.place_exit(executor, order.position_id, order.level)
        elif order.role == "grid_exit" and executor.active:
            self.place_entry(executor, order.level, executor.plan.levels[order.level], seeded=False)

    def boundary_reason(self, executor: ExecutorRuntime, bid: float, ask: float) -> str:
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

    def close_price(self, executor: ExecutorRuntime, quote: Event) -> float:
        return quote.bid if executor.plan.side == "long" else quote.ask

    def exit_all(self, ts: int, quote: Event, reason: str) -> None:
        for executor in self.executors:
            if executor.name == "pbot":
                self.exit_pbot(executor, ts, self.close_price(executor, quote), reason)
            else:
                self.exit_grid(executor, ts, self.close_price(executor, quote), reason)

    def exit_grid(self, executor: ExecutorRuntime, ts: int, price: float, reason: str) -> None:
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
