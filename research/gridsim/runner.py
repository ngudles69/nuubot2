from __future__ import annotations

from dataclasses import dataclass, field

from nuubot.executors.grid.grid import GridExecutor, GridExecutorConfig, GridPlan

from .config import BotConfig, Event, executor_investment, executor_side, is_entry_signal, require_grid_config, require_pyramidbot_config, require_tradebot_config, signal_entry_side
from .executor_registry import executor_family, primary_executor_name, secondary_executor_name
from .executor_validation import validate_executor_params
from .executors import grid as grid_executor
from .executors import pbot as pbot_executor
from .executors import pyramidbot as pyramidbot_executor
from .executors import tradebot as tradebot_executor
from .ledger import Ledger
from .order import Order
from .signal_contract import capabilities, check_signal_contract, payload_path_exists, requirement_for_executor, signal_missing_requirements
from .signaler_registry import signaler_module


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
class TradebotPlan:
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
        executor_kind = str(self.config.raw["executor"]["executor_kind"])
        primary_name = primary_executor_name(executor_kind)
        rows = [ExecutorRuntime(primary_name, "Executor 1", self.plan, self.ledger, self.events)]
        if self.second_plan is not None and self.second_ledger is not None:
            rows.append(ExecutorRuntime(secondary_executor_name(executor_kind), "Executor 2", self.second_plan, self.second_ledger, self.second_events))
        return rows


def validate_params(config: BotConfig) -> None:
    validate_executor_params(config.raw)
    module = signaler_module(config.signaler.signal_kind)
    module.validate_params(config.raw)
    check_signal_contract(str(config.raw["executor"]["executor_kind"]), config.signaler.signal_kind, capabilities(module))


class ManualGridRunner:
    def __init__(self, config: BotConfig) -> None:
        validate_params(config)
        self.config = config
        self.executor_kind = str(config.raw["executor"]["executor_kind"])
        self.raw_executor_kind = self.executor_kind
        self.executor_family = executor_family(self.executor_kind)
        self.signal_requirement = requirement_for_executor(self.executor_kind)
        self.config.account.reserve(executor_investment(config) * (2 if config.opp_executor else 1))
        side = executor_side(config)
        primary_name = primary_executor_name(self.executor_kind)
        self.primary = self.build_runtime(primary_name, "Executor 1", side)
        self.secondary = self.build_runtime(secondary_executor_name(self.executor_kind), "Executor 2", opposite_side(side)) if config.opp_executor else None
        self.executors = [self.primary, *([self.secondary] if self.secondary is not None else [])]
        self.ledger = self.primary.ledger
        self.plan = self.primary.plan
        self.events = self.primary.events
        self.pending_signal: Event | None = None
        self.signals: list[Event] = []
        module = signaler_module(config.signaler.signal_kind)
        signaler_data = module.load_data(config)
        self.signaler_rows = module.calc_data(config, signaler_data)
        module.validate_calc(self.signaler_rows)
        self.generated_signals = list(module.signals(self.signaler_rows))
        self.used_signals: set[str] = set()
        self.last_exit_ts = -1

    def build_plan(
        self,
        side: str,
        entry_price: float | None = None,
        signal_atr: float = 0.0,
        require_atr_bounds: bool = False,
    ) -> GridPlan:
        grid = require_grid_config(self.config)
        entry = entry_price if entry_price is not None else grid.entry_price
        sigdir_pct = grid.sigdir_pct
        oppdir_pct = grid.oppdir_pct
        if grid.sigdir_atr_multiple > 0 or grid.oppdir_atr_multiple > 0:
            if signal_atr <= 0:
                if require_atr_bounds:
                    raise RuntimeError("grid ATR bounds require signal atr > 0")
            else:
                sigdir_pct = grid.sigdir_atr_multiple * signal_atr / entry * 100
                oppdir_pct = grid.oppdir_atr_multiple * signal_atr / entry * 100
        above_entry_pct = sigdir_pct if side == "long" else oppdir_pct
        below_entry_pct = oppdir_pct if side == "long" else sigdir_pct
        return GridExecutor(
            GridExecutorConfig(
                grid.investment,
                above_entry_pct,
                below_entry_pct,
                grid.levels,
                grid.reserve_pct,
            )
        ).start_plan(side, entry)

    def build_runtime(self, name: str, title: str, side: str) -> ExecutorRuntime:
        if self.executor_family == pbot_executor.KIND:
            return ExecutorRuntime(name, title, self.build_pbot_plan(side), Ledger(self.config.account))
        if self.executor_family == pyramidbot_executor.KIND:
            return ExecutorRuntime(name, title, self.build_pyramidbot_plan(side), Ledger(self.config.account))
        if self.executor_family == tradebot_executor.KIND:
            return ExecutorRuntime(name, title, self.build_tradebot_plan(side), Ledger(self.config.account))
        return ExecutorRuntime(name, title, self.build_plan(side), Ledger(self.config.account))

    def grid_uses_atr_bounds(self) -> bool:
        grid = require_grid_config(self.config)
        return grid.sigdir_atr_multiple > 0 or grid.oppdir_atr_multiple > 0

    def grid_signal_ready(self, quote: Event, signal: Event, signal_id: str) -> bool:
        if not self.grid_uses_atr_bounds() or signal.atr > 0:
            return True
        self.primary.events.append(
            {
                "kind": "signal_skip",
                "ts": quote.ts,
                "reason": "missing_atr",
                "signal_id": signal_id,
                "signal_ts": signal.ts,
                "side": signal_entry_side(signal),
            }
        )
        return False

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

    def build_pyramidbot_plan(self, side: str, entry_price: float | None = None, one_r: float | None = None) -> PbotPlan:
        cfg = require_pyramidbot_config(self.config)
        entry = entry_price if entry_price is not None else cfg.entry_price
        distance = one_r if one_r is not None and one_r > 0 else max(entry * 0.01, 1e-8)
        stop = entry - distance if side == "long" else entry + distance
        adds = [entry + distance * value if side == "long" else entry - distance * value for value in cfg.add_r_multiples]
        levels = sorted([stop, entry, *adds])
        return PbotPlan(side, entry, min(levels), max(levels), levels, cfg.investment / max(1, 1 + len(adds)))

    def build_tradebot_plan(self, side: str, entry_price: float | None = None, stop_price: float | None = None, target_price: float | None = None) -> TradebotPlan:
        cfg = require_tradebot_config(self.config)
        entry = entry_price if entry_price is not None else cfg.entry_price
        stop = stop_price if stop_price is not None else entry
        levels = sorted([entry, stop, *([target_price] if target_price is not None else [])])
        return TradebotPlan(side, entry, min(levels), max(levels), levels, cfg.investment)

    def set_executor_sides(self, side: str) -> None:
        if self.executor_family == pbot_executor.KIND:
            self.primary.plan = self.build_pbot_plan(side)
        elif self.executor_family == pyramidbot_executor.KIND:
            self.primary.plan = self.build_pyramidbot_plan(side)
        elif self.executor_family == tradebot_executor.KIND:
            self.primary.plan = self.build_tradebot_plan(side)
        else:
            self.primary.plan = self.build_plan(side)
        if self.secondary is not None:
            self.secondary.plan = self.build_plan(opposite_side(side))
        self.plan = self.primary.plan

    def run(self) -> RunOutput:
        events = sorted((*self.config.events, *self.generated_signals), key=event_sort_key)
        for event in events:
            if event.kind == "signal":
                self.signals.append(event)
                if is_entry_signal(event) and not any(executor.active for executor in self.executors) and event.ts > self.last_exit_ts:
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
        if self.executor_family == pbot_executor.KIND:
            self.on_quote_pbot(quote)
            return
        if self.executor_family == pyramidbot_executor.KIND:
            self.on_quote_pyramidbot(quote)
            return
        if self.executor_family == tradebot_executor.KIND:
            self.on_quote_tradebot(quote)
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
        side = signal_entry_side(signal)
        signal_id = signal.signal_id or f"{signal.ts}:{side}"
        if signal_id in self.used_signals or signal.ts >= quote.ts or signal.ts <= self.last_exit_ts:
            self.pending_signal = None
            return
        if side in {"long", "short"}:
            if not self.grid_signal_ready(quote, signal, signal_id):
                self.used_signals.add(signal_id)
                self.pending_signal = None
                return
            self.set_executor_sides(side)
            self.start_all(quote.ts, quote, signal, signal_id)
            self.used_signals.add(signal_id)
        self.pending_signal = None

    def start_all(self, ts: int, quote: Event, signal: Event, signal_id: str) -> None:
        if self.executor_family == pbot_executor.KIND:
            entry_price = quote.ask if self.primary.plan.side == "long" else quote.bid
            self.primary.plan = self.build_pbot_plan(self.primary.plan.side, entry_price)
            self.plan = self.primary.plan
            self.start_pbot(self.primary, ts, entry_price, signal, signal_id)
            return
        if self.executor_family == pyramidbot_executor.KIND:
            entry_price = quote.ask if self.primary.plan.side == "long" else quote.bid
            self.start_pyramidbot(self.primary, ts, entry_price, signal, signal_id)
            return
        if self.executor_family == tradebot_executor.KIND:
            entry_price = quote.ask if self.primary.plan.side == "long" else quote.bid
            self.start_tradebot(self.primary, ts, entry_price, signal, signal_id)
            return
        for executor in self.executors:
            entry_price = quote.ask if executor.plan.side == "long" else quote.bid
            executor.plan = self.build_plan(executor.plan.side, entry_price, signal_atr=signal.atr, require_atr_bounds=True)
            if executor is self.primary:
                self.plan = executor.plan
            self.start_grid(executor, ts, entry_price, signal, signal_id)

    def start_grid(self, executor: ExecutorRuntime, ts: int, entry_price: float, signal: Event, signal_id: str) -> None:
        executor.active = True
        plan = executor.plan
        grid = require_grid_config(self.config)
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
                "atr": signal.atr,
                "sigdir_atr_multiple": grid.sigdir_atr_multiple,
                "oppdir_atr_multiple": grid.oppdir_atr_multiple,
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
        side = signal_entry_side(signal)
        signal_id = signal.signal_id or f"{signal.ts}:{side}"
        if signal_id in self.used_signals or signal.ts >= quote.ts or signal.ts <= self.last_exit_ts:
            self.pending_signal = None
            return
        if side in {"long", "short"}:
            self.set_executor_sides(side)
            self.start_all(quote.ts, quote, signal, signal_id)
            self.used_signals.add(signal_id)
        self.pending_signal = None

    def on_quote_pyramidbot(self, quote: Event) -> None:
        executor = self.primary
        if executor.active:
            self.manage_pyramidbot(executor, quote)
            if not executor.active:
                return
        if self.pending_signal is None or executor.active:
            return
        signal = self.pending_signal
        side = signal_entry_side(signal)
        signal_id = signal.signal_id or f"{signal.ts}:{side}"
        if signal_id in self.used_signals or signal.ts >= quote.ts or signal.ts <= self.last_exit_ts:
            self.pending_signal = None
            return
        if side in {"long", "short"}:
            self.set_executor_sides(side)
            self.start_all(quote.ts, quote, signal, signal_id)
            if self.primary.active:
                self.used_signals.add(signal_id)
        self.pending_signal = None

    def on_quote_tradebot(self, quote: Event) -> None:
        executor = self.primary
        if executor.active:
            self.manage_tradebot(executor, quote)
            if not executor.active:
                return
        if self.pending_signal is None or executor.active:
            return
        signal = self.pending_signal
        side = signal_entry_side(signal)
        signal_id = signal.signal_id or f"{signal.ts}:{side}"
        if signal_id in self.used_signals or signal.ts >= quote.ts or signal.ts <= self.last_exit_ts:
            self.pending_signal = None
            return
        if side in {"long", "short"}:
            self.set_executor_sides(side)
            self.start_all(quote.ts, quote, signal, signal_id)
            if self.primary.active:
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

    def start_pyramidbot(self, executor: ExecutorRuntime, ts: int, entry_price: float, signal: Event, signal_id: str) -> None:
        cfg = require_pyramidbot_config(self.config)
        missing = signal_missing_requirements(signal, self.signal_requirement)
        missing.extend(f"payload:{path}" for path in cfg.required_payload_paths if not payload_path_exists(signal.payload, path))
        if missing:
            executor.events.append({"kind": "signal_skip", "ts": ts, "reason": "missing_signal_requirements", "missing": missing, "signal_id": signal_id, "signal_ts": signal.ts})
            return
        one_r = signal.atr * cfg.atr_multiple
        if one_r <= 0:
            executor.events.append({"kind": "signal_skip", "ts": ts, "reason": "missing_atr", "signal_id": signal_id, "signal_ts": signal.ts})
            return
        side = executor.plan.side
        stop_price = entry_price - one_r if side == "long" else entry_price + one_r
        add_prices = [entry_price + one_r * value if side == "long" else entry_price - one_r * value for value in cfg.add_r_multiples]
        risk_cash = self.config.account.starting_equity * cfg.risk_pct / 100
        risk_qty = risk_cash / one_r
        planned_notional_per_initial_qty = entry_price + sum(price * multiplier for price, multiplier in zip(add_prices, cfg.add_size_multipliers, strict=True))
        max_qty = cfg.investment / planned_notional_per_initial_qty
        min_qty = cfg.min_notional / entry_price
        initial_qty = round(max(min(risk_qty, max_qty), min_qty), 8)
        executor.plan = self.build_pyramidbot_plan(side, entry_price, one_r)
        self.plan = executor.plan
        executor.active = True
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
                "side": side,
                "entry": entry_price,
                "lower": executor.plan.lower,
                "upper": executor.plan.upper,
                "levels": list(executor.plan.levels),
                "one_r": one_r,
                "stop_price": stop_price,
                "add_prices": add_prices,
                "atr": signal.atr,
                "atr_multiple": cfg.atr_multiple,
                "lock_r_multiple": cfg.lock_r_multiple,
                "trail_r_multiple": cfg.trail_r_multiple,
                "required_payload_paths": list(cfg.required_payload_paths),
                "signal_payload": signal.payload,
                "signal_id": signal_id,
                "signal_ts": signal.ts,
                "crossover_bar_ts": signal.crossover_bar_ts,
                "signal_bar_ts": signal.signal_bar_ts or signal.ts,
            }
        )
        order = self.place_pyramidbot_entry(executor, 0, initial_qty, entry_price)
        self.fill_order(executor, order, ts, entry_price, "taker")

    def start_tradebot(self, executor: ExecutorRuntime, ts: int, entry_price: float, signal: Event, signal_id: str) -> None:
        cfg = require_tradebot_config(self.config)
        one_r = signal.atr * cfg.atr_multiple
        if one_r <= 0:
            return
        side = executor.plan.side
        stop_distance = one_r * cfg.stop_r_multiple
        stop_price = entry_price - stop_distance if side == "long" else entry_price + stop_distance
        target_price = self.tradebot_target_price(entry_price, one_r, side)
        risk_cash = self.config.account.starting_equity * cfg.risk_pct / 100
        risk_qty = risk_cash / stop_distance
        max_qty = cfg.investment / entry_price
        min_qty = cfg.min_notional / entry_price
        qty = round(max(min(risk_qty, max_qty), min_qty), 8)
        executor.plan = self.build_tradebot_plan(side, entry_price, stop_price, target_price)
        self.plan = executor.plan
        executor.active = True
        executor.state = {
            "entry_price": entry_price,
            "one_r": one_r,
            "stop_price": stop_price,
            "target_price": target_price,
            "qty": qty,
            "best_price": entry_price,
        }
        executor.events.append(
            {
                "kind": "executor_start",
                "ts": ts,
                "side": side,
                "entry": entry_price,
                "lower": executor.plan.lower,
                "upper": executor.plan.upper,
                "levels": list(executor.plan.levels),
                "one_r": one_r,
                "stop_price": stop_price,
                "target_price": target_price,
                "atr": signal.atr,
                "atr_multiple": cfg.atr_multiple,
                "reward_r_multiple": cfg.reward_r_multiple,
                "stop_r_multiple": cfg.stop_r_multiple,
                "trail_stop": self.tradebot_trail_stop_enabled(),
                "trail_r_multiple": self.tradebot_trail_r_multiple(),
                "fixed_target": self.tradebot_has_fixed_target(),
                "signal_id": signal_id,
                "signal_ts": signal.ts,
                "crossover_bar_ts": signal.crossover_bar_ts,
                "signal_bar_ts": signal.signal_bar_ts or signal.ts,
            }
        )
        order = self.place_tradebot_entry(executor, qty, entry_price)
        self.fill_order(executor, order, ts, entry_price, "taker")

    def manage_tradebot(self, executor: ExecutorRuntime, quote: Event) -> None:
        side = executor.plan.side
        self.trail_tradebot_stop(executor, quote)
        stop_price = float(executor.state["stop_price"])
        target_price = executor.state.get("target_price")
        if side == "long":
            if quote.bid <= stop_price:
                self.exit_tradebot(executor, quote.ts, stop_price, "stop")
                self.last_exit_ts = quote.ts
                return
            if isinstance(target_price, int | float) and quote.bid >= float(target_price):
                self.exit_tradebot(executor, quote.ts, float(target_price), "target")
                self.last_exit_ts = quote.ts
                return
        else:
            if quote.ask >= stop_price:
                self.exit_tradebot(executor, quote.ts, stop_price, "stop")
                self.last_exit_ts = quote.ts
                return
            if isinstance(target_price, int | float) and quote.ask <= float(target_price):
                self.exit_tradebot(executor, quote.ts, float(target_price), "target")
                self.last_exit_ts = quote.ts

    def trail_tradebot_stop(self, executor: ExecutorRuntime, quote: Event) -> None:
        if not self.tradebot_trail_stop_enabled():
            return
        one_r = float(executor.state["one_r"])
        trail_r_multiple = self.tradebot_trail_r_multiple()
        side = executor.plan.side
        if side == "long":
            best = max(float(executor.state["best_price"]), quote.bid)
            executor.state["best_price"] = best
            executor.state["stop_price"] = max(float(executor.state["stop_price"]), best - trail_r_multiple * one_r)
        else:
            best = min(float(executor.state["best_price"]), quote.ask)
            executor.state["best_price"] = best
            executor.state["stop_price"] = min(float(executor.state["stop_price"]), best + trail_r_multiple * one_r)

    def tradebot_target_price(self, entry_price: float, one_r: float, side: str) -> float | None:
        if not self.tradebot_has_fixed_target():
            return None
        cfg = require_tradebot_config(self.config)
        target_distance = one_r * cfg.reward_r_multiple
        return entry_price + target_distance if side == "long" else entry_price - target_distance

    def tradebot_has_fixed_target(self) -> bool:
        return self.raw_executor_kind_value() not in {"trailing-tradebot"}

    def tradebot_trail_stop_enabled(self) -> bool:
        return self.raw_executor_kind_value() in {"trailing-tradebot"} or require_tradebot_config(self.config).trail_stop

    def tradebot_trail_r_multiple(self) -> float:
        if self.raw_executor_kind_value() in {"trailing-tradebot"}:
            return 1.0
        return require_tradebot_config(self.config).trail_r_multiple

    def raw_executor_kind_value(self) -> str:
        return str(getattr(self, "raw_executor_kind", self.executor_kind))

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

    def manage_pyramidbot(self, executor: ExecutorRuntime, quote: Event) -> None:
        side = executor.plan.side
        stop_price = float(executor.state["stop_price"])
        if side == "long" and quote.bid <= stop_price:
            self.exit_pyramidbot(executor, quote.ts, stop_price, "stop")
            self.last_exit_ts = quote.ts
            return
        if side == "short" and quote.ask >= stop_price:
            self.exit_pyramidbot(executor, quote.ts, stop_price, "stop")
            self.last_exit_ts = quote.ts
            return
        self.try_pyramidbot_add(executor, quote)
        self.trail_pyramidbot_stop(executor, quote)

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
            stop_price = self.pbot_stop_after_add(executor, qty, price, quote)
            if stop_price > quote.bid:
                return
        else:
            stop_price = self.pbot_stop_after_add(executor, qty, price, quote)
            if stop_price < quote.ask:
                return
        order = self.place_pbot_entry(executor, add_count + 1, qty, price)
        self.fill_order(executor, order, quote.ts, price, "taker")
        executor.state["stop_price"] = stop_price
        executor.state["add_count"] = add_count + 1
        executor.events.append({"kind": "pbot_add", "ts": quote.ts, "side": side, "price": price, "qty": qty, "stop_price": executor.state["stop_price"], "add_count": add_count + 1})

    def try_pyramidbot_add(self, executor: ExecutorRuntime, quote: Event) -> None:
        cfg = require_pyramidbot_config(self.config)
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
        stop_price = self.pyramidbot_stop_after_add(executor, qty, price, quote)
        if side == "long" and stop_price > quote.bid:
            return
        if side == "short" and stop_price < quote.ask:
            return
        order = self.place_pyramidbot_entry(executor, add_count + 1, qty, price)
        self.fill_order(executor, order, quote.ts, price, "taker")
        executor.state["stop_price"] = stop_price
        executor.state["add_count"] = add_count + 1
        executor.events.append(
            {
                "kind": "pyramidbot_add",
                "ts": quote.ts,
                "side": side,
                "price": price,
                "qty": qty,
                "stop_price": stop_price,
                "add_count": add_count + 1,
            }
        )

    def pbot_stop_after_add(self, executor: ExecutorRuntime, qty: float, price: float, quote: Event) -> float:
        break_even = self.pbot_break_even_stop(executor, qty, price)
        trail_stop = self.pbot_quote_trail_stop(executor, quote)
        current_stop = float(executor.state["stop_price"])
        if executor.plan.side == "long":
            return max(current_stop, break_even, trail_stop)
        return min(current_stop, break_even, trail_stop)

    def pyramidbot_stop_after_add(self, executor: ExecutorRuntime, qty: float, price: float, quote: Event) -> float:
        lock_stop = self.pyramidbot_locked_stop(executor, qty, price)
        trail_stop = self.pyramidbot_quote_trail_stop(executor, quote)
        current_stop = float(executor.state["stop_price"])
        if executor.plan.side == "long":
            return max(current_stop, lock_stop, trail_stop)
        return min(current_stop, lock_stop, trail_stop)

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

    def pyramidbot_locked_stop(self, executor: ExecutorRuntime, add_qty: float = 0.0, add_price: float = 0.0) -> float:
        cfg = require_pyramidbot_config(self.config)
        account = self.config.account
        slip = account.slippage_pct / 100
        taker_fee = account.taker_fee_pct / 100
        cash = 0.0
        qty = 0.0
        for position in executor.ledger.open_positions():
            cash += position.cash
            qty += abs(position.qty)
        if add_qty > 0 and add_price > 0:
            if executor.plan.side == "long":
                fill_price = account.fill_price("buy", add_price)
                cash -= add_qty * fill_price + account.fee(add_qty * fill_price, "taker")
            else:
                fill_price = account.fill_price("sell", add_price)
                cash += add_qty * fill_price - account.fee(add_qty * fill_price, "taker")
            qty += add_qty
        if qty <= 0:
            return float(executor.state["stop_price"])
        lock_cash = cfg.lock_r_multiple * float(executor.state["initial_qty"]) * float(executor.state["one_r"])
        if executor.plan.side == "long":
            return (lock_cash - cash) / (qty * (1 - slip) * (1 - taker_fee))
        return (cash - lock_cash) / (qty * (1 + slip) * (1 + taker_fee))

    def trail_pbot_stop(self, executor: ExecutorRuntime, quote: Event) -> None:
        if int(executor.state["add_count"]) < 1:
            return
        if executor.plan.side == "long":
            executor.state["stop_price"] = max(
                float(executor.state["stop_price"]),
                self.pbot_basket_break_even_stop(executor),
                self.pbot_quote_trail_stop(executor, quote),
            )
        else:
            executor.state["stop_price"] = min(
                float(executor.state["stop_price"]),
                self.pbot_basket_break_even_stop(executor),
                self.pbot_quote_trail_stop(executor, quote),
            )

    def trail_pyramidbot_stop(self, executor: ExecutorRuntime, quote: Event) -> None:
        if int(executor.state["add_count"]) < 1:
            return
        if executor.plan.side == "long":
            executor.state["stop_price"] = max(
                float(executor.state["stop_price"]),
                self.pyramidbot_locked_stop(executor),
                self.pyramidbot_quote_trail_stop(executor, quote),
            )
        else:
            executor.state["stop_price"] = min(
                float(executor.state["stop_price"]),
                self.pyramidbot_locked_stop(executor),
                self.pyramidbot_quote_trail_stop(executor, quote),
            )

    def pbot_quote_trail_stop(self, executor: ExecutorRuntime, quote: Event) -> float:
        cfg = self.require_pbot()
        one_r = float(executor.state["one_r"])
        if executor.plan.side == "long":
            return quote.bid - cfg.trail_r_multiple * one_r
        return quote.ask + cfg.trail_r_multiple * one_r

    def pyramidbot_quote_trail_stop(self, executor: ExecutorRuntime, quote: Event) -> float:
        cfg = require_pyramidbot_config(self.config)
        one_r = float(executor.state["one_r"])
        if executor.plan.side == "long":
            return quote.bid - cfg.trail_r_multiple * one_r
        return quote.ask + cfg.trail_r_multiple * one_r

    def pbot_basket_break_even_stop(self, executor: ExecutorRuntime) -> float:
        account = self.config.account
        slip = account.slippage_pct / 100
        taker_fee = account.taker_fee_pct / 100
        cash = 0.0
        qty = 0.0
        for position in executor.ledger.open_positions():
            cash += position.cash
            qty += abs(position.qty)
        if qty <= 0:
            return float(executor.state["stop_price"])
        if executor.plan.side == "long":
            return -cash / (qty * (1 - slip) * (1 - taker_fee))
        return cash / (qty * (1 + slip) * (1 + taker_fee))

    def place_pbot_entry(self, executor: ExecutorRuntime, add_index: int, qty: float, price: float) -> Order:
        side = "buy" if executor.plan.side == "long" else "sell"
        position_id = f"{executor.name}:{executor.plan.side}:add:{add_index}:cycle:{executor.ledger.next_order_id}"
        return executor.ledger.order(position_id, "entry", side, "market", add_index, qty, price)

    def place_pyramidbot_entry(self, executor: ExecutorRuntime, add_index: int, qty: float, price: float) -> Order:
        side = "buy" if executor.plan.side == "long" else "sell"
        position_id = f"{executor.name}:{executor.plan.side}:add:{add_index}:cycle:{executor.ledger.next_order_id}"
        return executor.ledger.order(position_id, "entry", side, "market", add_index, qty, price)

    def place_tradebot_entry(self, executor: ExecutorRuntime, qty: float, price: float) -> Order:
        side = "buy" if executor.plan.side == "long" else "sell"
        position_id = f"{executor.name}:{executor.plan.side}:trade:cycle:{executor.ledger.next_order_id}"
        return executor.ledger.order(position_id, "entry", side, "market", 0, qty, price)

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

    def exit_pyramidbot(self, executor: ExecutorRuntime, ts: int, price: float, reason: str) -> None:
        if not executor.active:
            return
        executor.ledger.cancel_open_orders()
        for position in list(executor.ledger.open_positions()):
            side = "sell" if position.qty > 0 else "buy"
            order = executor.ledger.order(position.position_id, reason, side, "market", position.level, abs(position.qty), price)
            executor.ledger.fill(order, ts, price, "taker")
        executor.events.append(
            {
                "kind": "executor_stop",
                "ts": ts,
                "side": executor.plan.side,
                "reason": reason,
                "lower": executor.plan.lower,
                "upper": executor.plan.upper,
                "stop_price": executor.state.get("stop_price"),
            }
        )
        executor.active = False

    def exit_tradebot(self, executor: ExecutorRuntime, ts: int, price: float, reason: str) -> None:
        if not executor.active:
            return
        executor.ledger.cancel_open_orders()
        for position in list(executor.ledger.open_positions()):
            side = "sell" if position.qty > 0 else "buy"
            order = executor.ledger.order(position.position_id, reason, side, "market", position.level, abs(position.qty), price)
            executor.ledger.fill(order, ts, price, "taker")
        executor.events.append(
            {
                "kind": "executor_stop",
                "ts": ts,
                "side": executor.plan.side,
                "reason": reason,
                "lower": executor.plan.lower,
                "upper": executor.plan.upper,
                "stop_price": executor.state.get("stop_price"),
                "target_price": executor.state.get("target_price"),
            }
        )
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
        if self.executor_family in {pbot_executor.KIND, pyramidbot_executor.KIND, tradebot_executor.KIND}:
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
            if self.executor_family == pbot_executor.KIND:
                self.exit_pbot(executor, ts, self.close_price(executor, quote), reason)
            elif self.executor_family == pyramidbot_executor.KIND:
                self.exit_pyramidbot(executor, ts, self.close_price(executor, quote), reason)
            elif self.executor_family == tradebot_executor.KIND:
                self.exit_tradebot(executor, ts, self.close_price(executor, quote), reason)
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
