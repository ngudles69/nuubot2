from __future__ import annotations

from .config import BotConfig, Event, executor_investment, executor_side, require_tradebot_config
from .executor_registry import executor_family, primary_executor_name, secondary_executor_name
from .executor_validation import validate_executor_params
from .ledger import Ledger
from .order import Order
from .runner import ExecutorRuntime, ManualGridRunner, RunOutput, event_sort_key, opposite_side
from .signalers import emacross, manual
from .simaccount import SimAccount


class SimRunner(ManualGridRunner):
    def __init__(self, config: BotConfig) -> None:
        self.validate_params(config)
        self.config = config
        self.raw_executor_kind = str(config.raw["executor"]["executor_kind"])
        self.executor_kind = executor_family(self.raw_executor_kind)
        self.executor_family = self.executor_kind
        self.sim_account = SimAccount()
        self.config.account.reserve(executor_investment(config) * (2 if config.opp_executor else 1))
        side = executor_side(config)
        self.primary = self.build_runtime(primary_executor_name(self.raw_executor_kind), "Executor 1", side)
        self.secondary = self.build_runtime(secondary_executor_name(self.raw_executor_kind), "Executor 2", opposite_side(side)) if config.opp_executor else None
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

    def validate_params(self, config: BotConfig) -> None:
        validate_executor_params(config.raw)
        if config.signaler.signal_kind == manual.KIND:
            manual.validate_params(config.raw)
        elif config.signaler.signal_kind == emacross.KIND:
            emacross.validate_params(config.raw)

    def build_runtime(self, name: str, title: str, side: str) -> ExecutorRuntime:
        if self.executor_kind == "pbot":
            return ExecutorRuntime(name, title, self.build_pbot_plan(side), Ledger(self.config.account))
        if self.executor_kind == "tradebot":
            return ExecutorRuntime(name, title, self.build_tradebot_plan(side), Ledger(self.config.account))
        return ExecutorRuntime(name, title, self.build_plan(side), Ledger(self.config.account))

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
                self.sim_account.set_quote(last_quote)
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
        self.sim_account.process_quote(quote, self.on_account_fill)
        super().on_quote(quote)

    def match_one_limit(self, executor: ExecutorRuntime, ts: int, bid: float, ask: float) -> None:
        _ = executor, ts, bid, ask

    def on_account_fill(self, executor: ExecutorRuntime, order: Order, fill: object) -> None:
        _ = fill
        if self.executor_kind != "grid":
            return
        if order.role == "entry":
            self.place_exit(executor, order.position_id, order.level)
        elif order.role == "grid_exit" and executor.active:
            self.place_entry(executor, order.level, executor.plan.levels[order.level], seeded=False)

    def place_entry(self, executor: ExecutorRuntime, level: int, price: float, seeded: bool) -> Order:
        side = "buy" if executor.plan.side == "long" else "sell"
        qty = round(executor.plan.per_level_notional / price, 8)
        position_id = f"{executor.name}:{executor.plan.side}:level:{level}:cycle:{executor.ledger.next_order_id}"
        return self.sim_account.place_order(
            executor,
            position_id=position_id,
            role="entry",
            side=side,
            order_type="market" if seeded else "limit",
            level=level,
            qty=qty,
            price=price,
            ts=self.sim_account.current_ts(),
            fill_callback=self.on_account_fill,
        )

    def place_exit(self, executor: ExecutorRuntime, position_id: str, level: int) -> None:
        position = executor.ledger.positions[position_id]
        price = executor.plan.levels[level + 1] if executor.plan.side == "long" else executor.plan.levels[level - 1]
        side = "sell" if executor.plan.side == "long" else "buy"
        self.sim_account.place_order(
            executor,
            position_id=position_id,
            role="grid_exit",
            side=side,
            order_type="limit",
            level=level,
            qty=abs(position.qty),
            price=price,
            ts=self.sim_account.current_ts(),
            fill_callback=self.on_account_fill,
        )

    def fill_order(self, executor: ExecutorRuntime, order: Order, ts: int, price: float, liquidity: str) -> None:
        if order.status != "open":
            return
        self.sim_account.fill_existing_order(executor, order, ts, price, liquidity, self.on_account_fill)

    def place_pbot_entry(self, executor: ExecutorRuntime, add_index: int, qty: float, price: float) -> Order:
        side = "buy" if executor.plan.side == "long" else "sell"
        position_id = f"{executor.name}:{executor.plan.side}:add:{add_index}:cycle:{executor.ledger.next_order_id}"
        return self.sim_account.place_order(
            executor,
            position_id=position_id,
            role="entry",
            side=side,
            order_type="market",
            level=add_index,
            qty=qty,
            price=price,
            ts=self.sim_account.current_ts(),
            fill_callback=self.on_account_fill,
        )

    def place_tradebot_entry(self, executor: ExecutorRuntime, qty: float, price: float) -> Order:
        side = "buy" if executor.plan.side == "long" else "sell"
        position_id = f"{executor.name}:{executor.plan.side}:trade:cycle:{executor.ledger.next_order_id}"
        cfg = require_tradebot_config(self.config)
        return self.sim_account.place_order(
            executor,
            position_id=position_id,
            role="entry",
            side=side,
            order_type="market",
            level=0,
            qty=qty,
            price=price,
            ts=self.sim_account.current_ts(),
            min_notional=cfg.min_notional,
            fill_callback=self.on_account_fill,
        )

    def try_pbot_add(self, executor: ExecutorRuntime, quote: Event) -> None:
        while True:
            add_count = int(executor.state["add_count"])
            before_fills = len(executor.ledger.fills)
            super().try_pbot_add(executor, quote)
            if int(executor.state["add_count"]) == add_count or len(executor.ledger.fills) == before_fills:
                return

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
        qty = round(min(risk_qty, max_qty), 8)
        executor.plan = self.build_tradebot_plan(side, entry_price, stop_price, target_price)
        self.plan = executor.plan
        executor.state = {
            "entry_price": entry_price,
            "one_r": one_r,
            "stop_price": stop_price,
            "target_price": target_price,
            "qty": qty,
            "best_price": entry_price,
        }
        if qty * entry_price < cfg.min_notional:
            self.place_tradebot_entry(executor, qty, entry_price)
            return
        executor.active = True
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
        self.place_tradebot_entry(executor, qty, entry_price)

    def exit_all(self, ts: int, quote: Event, reason: str) -> None:
        self.sim_account.set_quote(quote)
        for executor in self.executors:
            if self.executor_kind == "pbot":
                self.exit_pbot(executor, ts, self.close_price(executor, quote), reason)
            elif self.executor_kind == "tradebot":
                self.exit_tradebot(executor, ts, self.close_price(executor, quote), reason)
            else:
                self.exit_grid(executor, ts, self.close_price(executor, quote), reason)

    def exit_grid(self, executor: ExecutorRuntime, ts: int, price: float, reason: str) -> None:
        if not executor.active:
            return
        self.close_executor_positions(executor, ts, price, reason)
        executor.events.append({"kind": "executor_stop", "ts": ts, "side": executor.plan.side, "reason": reason, "lower": executor.plan.lower, "upper": executor.plan.upper})
        executor.active = False

    def exit_pbot(self, executor: ExecutorRuntime, ts: int, price: float, reason: str) -> None:
        if not executor.active:
            return
        self.close_executor_positions(executor, ts, price, reason)
        executor.events.append({"kind": "executor_stop", "ts": ts, "side": executor.plan.side, "reason": reason, "lower": executor.plan.lower, "upper": executor.plan.upper, "stop_price": executor.state.get("stop_price")})
        executor.active = False

    def exit_tradebot(self, executor: ExecutorRuntime, ts: int, price: float, reason: str) -> None:
        if not executor.active:
            return
        self.close_executor_positions(executor, ts, price, reason)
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

    def close_executor_positions(self, executor: ExecutorRuntime, ts: int, price: float, reason: str) -> None:
        self.sim_account.cancel_open_orders(executor)
        for position in list(executor.ledger.open_positions()):
            side = "sell" if position.qty > 0 else "buy"
            self.sim_account.place_order(
                executor,
                position_id=position.position_id,
                role=reason,
                side=side,
                order_type="market",
                level=position.level,
                qty=abs(position.qty),
                price=price,
                ts=ts,
                fill_callback=self.on_account_fill,
            )
