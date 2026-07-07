from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from datetime import datetime, timezone
from html import escape
from bisect import bisect_right
import json
from math import sqrt
from pathlib import Path
import sqlite3
from statistics import mean, stdev
from time import perf_counter
from typing import Any

import polars as pl
from nautilus_trader.backtest.engine import BacktestEngine
from nautilus_trader.config import BacktestEngineConfig, LoggingConfig, StrategyConfig
from nautilus_trader.model.data import Bar, BarSpecification, BarType, QuoteTick
from nautilus_trader.model.enums import (
    AccountType,
    AggregationSource,
    BarAggregation,
    OmsType,
    OrderSide,
    PositionSide,
    PriceType,
    TimeInForce,
)
from nautilus_trader.model.identifiers import ClientOrderId, InstrumentId, PositionId, Venue
from nautilus_trader.model.objects import Money
from nautilus_trader.persistence.catalog import ParquetDataCatalog
from nautilus_trader.test_kit.providers import TestInstrumentProvider
from nautilus_trader.trading.strategy import Strategy

from nuubot.core.loop import bar_open_event
from nuubot.executors.grid.grid import GridExecutor, GridExecutorConfig
from nuubot.executors.trade.trade import TradeExecutor, TradeExecutorConfig, TradePlan
from nuubot.signalers.emacross.emacross import build_emacross_rows, check as check_emacross


DATA_ROOT = Path(r"C:\workspace\data\parquet")
QUOTE_ROOT = Path(r"C:\workspace\data\nautilus\quotes")
RESULT_ROOT = Path("workspace/results")
STARTING_BALANCE_USDT = 10_000.0
GRID_INVESTMENT_USDT = 1_000.0
DEFAULT_CANDLE_STYLE = "mt5-outline"
DEFAULT_CANDLE_COLOR = "#15803d"
DEFAULT_CHART_SETTINGS_VERSION = 1
CHART_BAR_US = 3_600_000_000
CHART_RIGHT_PAD_BARS = 100


def chart_settings(candle_style: str, candle_color: str) -> dict[str, Any]:
    if candle_style == "mt5-outline":
        candle = {
            "style": candle_style,
            "upColor": candle_color,
            "downColor": "transparent",
            "upBorderColor": candle_color,
            "downBorderColor": candle_color,
        }
    else:
        candle = {
            "style": candle_style,
            "upColor": "#22c55e",
            "downColor": "#ef4444",
            "upBorderColor": "#22c55e",
            "downBorderColor": "#ef4444",
        }
    return {
        "version": DEFAULT_CHART_SETTINGS_VERSION,
        "candles": candle,
        "signals": {
            "bullColor": "#22c55e",
            "bearColor": "#ef4444",
        },
        "fills": {
            "entryColor": "#9ca3af",
            "exitProfitColor": "#22c55e",
            "exitLossColor": "#ef4444",
        },
        "overlays": {
            "long": {
                "color": "#22c55e",
                "boxWidth": 1.4,
                "boxOpacity": 0.9,
                "lineWidth": 0.9,
                "lineOpacity": 0.42,
            },
            "short": {
                "color": "#ef4444",
                "boxWidth": 1.4,
                "boxOpacity": 0.9,
                "lineWidth": 0.9,
                "lineOpacity": 0.42,
            },
            "entry": {
                "color": "#cbd5e1",
                "boxWidth": 1.2,
                "boxOpacity": 0.7,
                "lineWidth": 1.1,
                "lineOpacity": 0.78,
            },
            "default": {
                "color": "#94a3b8",
                "boxWidth": 1.2,
                "boxOpacity": 0.75,
                "lineWidth": 0.8,
                "lineOpacity": 0.35,
            },
            "dash": "dashed",
        },
        "volume": {
            "upColor": "rgba(34,197,94,.48)",
            "downColor": "rgba(239,68,68,.48)",
        },
        "equity": {
            "aboveColor": "#22c55e",
            "belowColor": "#ef4444",
            "baselineColor": "rgba(148,163,184,.32)",
            "step": "end",
        },
        "indicators": {
            "ema9Color": "#f59e0b",
            "ema21Color": "#06b6d4",
            "ema200Color": "#a855f7",
        },
    }


@dataclass
class Timer:
    values: dict[str, float] = field(default_factory=dict)

    def time(self, name: str):
        return TimedBlock(self, name)


class TimedBlock:
    def __init__(self, timer: Timer, name: str) -> None:
        self.timer = timer
        self.name = name
        self.started = 0.0

    def __enter__(self) -> None:
        self.started = perf_counter()

    def __exit__(self, exc_type, exc, tb) -> None:
        self.timer.values[self.name] = round(perf_counter() - self.started, 6)


@dataclass(frozen=True)
class RunConfig:
    symbol: str
    timeframe: str
    start: str
    end: str
    data_root: Path
    quote_root: Path
    quotes: str
    result_root: Path
    candle_style: str
    candle_color: str
    run_id: str = ""
    executor_config: dict[str, Any] | None = None


class EmaBotConfig(StrategyConfig, frozen=True):
    bot_name: str
    bar_type: BarType
    instrument_id: InstrumentId
    rows: tuple[dict[str, Any], ...]
    starting_balance: float


class TradeProofBotConfig(EmaBotConfig, frozen=True):
    risk_pct: float


class GridProofBotConfig(EmaBotConfig, frozen=True):
    investment: float
    upper_pct: float
    lower_pct: float
    levels: int
    close_at_ns: int | None


class TradeProofBot(Strategy):
    def __init__(self, config: TradeProofBotConfig) -> None:
        super().__init__(config)
        self.bar_type = config.bar_type
        self.instrument_id = config.instrument_id
        self.rows = sorted(config.rows, key=lambda row: int(row["ts_ns"]))
        self.rows_by_ts = {int(row["ts_ns"]): row for row in self.rows}
        self.risk_pct = config.risk_pct
        self.executor = TradeExecutor(TradeExecutorConfig(risk_pct=config.risk_pct))
        self.cash = config.starting_balance
        self.active_position_id: PositionId | None = None
        self.active_side = ""
        self.tp_price = 0.0
        self.sl_price = 0.0
        self.pending_plans: dict[str, TradePlan] = {}
        self.order_seq = 0
        self.previous_closed_row: dict[str, Any] | None = None

    def on_start(self) -> None:
        self.subscribe_bars(self.bar_type)

    def on_stop(self) -> None:
        if self.pending_plans:
            self.cancel_all_orders(self.instrument_id)
            self.pending_plans.clear()

    def on_bar(self, bar: Bar) -> None:
        row = self.rows_by_ts.get(int(bar.ts_event))
        if row is None:
            return

        # Exit active position.
        if self.active_position_id is not None:
            reason = self.executor.exit_reason(self.active_side, float(bar.high), float(bar.low), self.tp_price, self.sl_price)
            if reason:
                self.close_active(reason)
            self.previous_closed_row = row
            return

        if self.pending_plans:
            self.previous_closed_row = row
            return
        event = bar_open_event(row, self.previous_closed_row, CHART_BAR_US)
        if event is not None:
            signal = check_emacross(event.previous_closed_bar)
            plan = self.executor.entry_plan(signal, event.current_open_price, self.cash)
            if plan is not None:
                self.open_trade(plan)
        self.previous_closed_row = row

    def on_order_filled(self, event) -> None:
        if not str(event.position_id).startswith("tradebot:"):
            return
        if event.order_side.name == "BUY":
            signed = float(event.last_qty)
        else:
            signed = -float(event.last_qty)
        self.cash -= signed * float(event.last_px)
        self.cash -= money_value(event.commission)
        role = role_from_client_order_id(str(event.client_order_id))
        position_key = str(event.position_id)
        if role == "entry" and position_key in self.pending_plans:
            plan = self.pending_plans.pop(position_key)
            self.active_position_id = event.position_id
            self.active_side = plan.side
            self.tp_price = plan.tp_price
            self.sl_price = plan.sl_price
        elif role != "entry" and event.position_id == self.active_position_id:
            self.active_position_id = None
            self.active_side = ""
            self.tp_price = 0.0
            self.sl_price = 0.0

    def open_trade(self, plan: TradePlan) -> None:
        instrument = self.cache.instrument(self.instrument_id)
        quantity = instrument.make_qty(plan.notional / plan.entry_price)
        if float(quantity) <= 0:
            return
        self.order_seq += 1
        position_id = PositionId(f"tradebot:{self.order_seq}")
        order = self.order_factory.limit(
            instrument_id=self.instrument_id,
            order_side=OrderSide.BUY if plan.side == "long" else OrderSide.SELL,
            quantity=quantity,
            price=instrument.make_price(plan.entry_price),
            time_in_force=TimeInForce.GTC,
            client_order_id=ClientOrderId(f"tradebot-{self.order_seq}-entry"),
            tags=[
                "bot:tradebot",
                "role:entry",
                f"side:{plan.side}",
                f"signal:{plan.signal_id}",
                f"entry:{plan.entry_price:.8f}",
                f"tp:{plan.tp_price:.8f}",
                f"sl:{plan.sl_price:.8f}",
            ],
        )
        self.submit_order(order, position_id=position_id)
        self.pending_plans[str(position_id)] = plan

    def close_active(self, reason: str) -> None:
        if self.active_position_id is None:
            return
        instrument = self.cache.instrument(self.instrument_id)
        position = self.cache.position(self.active_position_id)
        if position is None:
            raise RuntimeError(f"missing active tradebot position: {self.active_position_id}")
        self.order_seq += 1
        order = self.order_factory.market(
            instrument_id=self.instrument_id,
            order_side=OrderSide.SELL if self.active_side == "long" else OrderSide.BUY,
            quantity=instrument.make_qty(float(position.quantity)),
            time_in_force=TimeInForce.GTC,
            reduce_only=True,
            client_order_id=ClientOrderId(f"tradebot-{self.order_seq}-{reason}"),
            tags=["bot:tradebot", f"role:{reason}", f"side:{self.active_side}"],
        )
        self.submit_order(order, position_id=self.active_position_id)


class GridProofBot(Strategy):
    def __init__(self, config: GridProofBotConfig) -> None:
        super().__init__(config)
        self.bar_type = config.bar_type
        self.instrument_id = config.instrument_id
        self.rows_by_ts = {int(row["ts_ns"]): row for row in config.rows}
        self.executor = GridExecutor(
            GridExecutorConfig(
                investment=config.investment,
                upper_pct=config.upper_pct,
                lower_pct=config.lower_pct,
                levels=config.levels,
            )
        )
        self.active = False
        self.active_side = ""
        self.upper = 0.0
        self.lower = 0.0
        self.levels: list[float] = []
        self.per_level_notional = 0.0
        self.level_positions: dict[int, PositionId] = {}
        self.submitted_exit_positions: set[str] = set()
        self.order_seq = 0
        self.pending_signal: dict[str, Any] | None = None
        self.used_signal_ids: set[str] = set()
        self.last_grid_exit_ts_ns = 0
        self.close_at_ns = config.close_at_ns
        self.events: list[dict[str, Any]] = []

    def on_start(self) -> None:
        self.subscribe_bars(self.bar_type)
        self.subscribe_quote_ticks(self.instrument_id)

    def on_stop(self) -> None:
        pass

    def on_bar(self, bar: Bar) -> None:
        row = self.rows_by_ts.get(int(bar.ts_event))
        if row is None:
            return
        signal = check_emacross(row)
        if signal is not None:
            self.pending_signal = signal

    def on_quote_tick(self, tick: QuoteTick) -> None:
        bid = float(tick.bid_price)
        ask = float(tick.ask_price)
        ts_ns = int(tick.ts_event)

        if self.active and self.close_at_ns is not None and ts_ns >= self.close_at_ns:
            self.pending_signal = None
            self.last_grid_exit_ts_ns = ts_ns
            self.exit_grid("run_end", ts_ns)
            return

        reason = self.boundary_reason(bid, ask)
        if self.active and reason:
            self.pending_signal = None
            self.last_grid_exit_ts_ns = ts_ns
            self.exit_grid(reason, ts_ns)
            return

        if self.pending_signal is None:
            return
        signal_id = str(self.pending_signal["signal_id"])
        if signal_id in self.used_signal_ids:
            self.pending_signal = None
            return
        signal_ts_us = self.pending_signal.get("signal_ts_us")
        if signal_ts_us is None or int(signal_ts_us) * 1000 >= ts_ns:
            return
        if int(signal_ts_us) * 1000 <= self.last_grid_exit_ts_ns:
            self.pending_signal = None
            return
        side = str(self.pending_signal["side"])
        if side in {"long", "short"} and not self.active:
            self.start_grid(side, ask if side == "long" else bid, ts_ns)
        self.used_signal_ids.add(signal_id)
        self.pending_signal = None

    def on_order_filled(self, event) -> None:
        tags = self.order_tags(event.client_order_id)
        if tags.get("bot") != "gridbot":
            return
        role = tags.get("role")
        if role not in {"entry", "grid_exit"}:
            return
        level = int(tags["level"])
        if role == "grid_exit":
            if self.active:
                self.place_grid_entry(level, self.levels[level], self.per_level_notional, seeded=False)
            return
        if role != "entry" or str(event.position_id) in self.submitted_exit_positions:
            return
        if self.active_side == "long" and level + 1 < len(self.levels):
            self.place_grid_exit(level, self.levels[level + 1], event.position_id)
        elif self.active_side == "short" and level - 1 >= 0:
            self.place_grid_exit(level, self.levels[level - 1], event.position_id)

    def start_grid(self, side: str, entry_price: float, ts_ns: int) -> None:
        plan = self.executor.start_plan(side, entry_price)
        self.active = True
        self.active_side = side
        self.upper = plan.upper
        self.lower = plan.lower
        self.levels = list(plan.levels)
        self.per_level_notional = plan.per_level_notional
        self.level_positions.clear()
        self.submitted_exit_positions.clear()
        self.events.append(
            {
                "kind": "executor_start",
                "ts_event": ts_ns,
                "side": side,
                "entry": round(entry_price, 8),
                "lower": round(plan.lower, 8),
                "upper": round(plan.upper, 8),
                "levels": [round(level, 8) for level in plan.levels],
            }
        )

        if side == "long":
            for level in range(max(plan.current_level, 1), len(self.levels) - 1):
                self.place_grid_entry(level, entry_price, plan.per_level_notional, seeded=True)
            for level in range(1, max(plan.current_level, 1)):
                self.place_grid_entry(level, self.levels[level], plan.per_level_notional, seeded=False)
            return

        for level in range(1, min(plan.current_level, len(self.levels) - 2) + 1):
            self.place_grid_entry(level, entry_price, plan.per_level_notional, seeded=True)
        for level in range(max(plan.current_level + 1, 1), len(self.levels) - 1):
            self.place_grid_entry(level, self.levels[level], plan.per_level_notional, seeded=False)

    def place_grid_entry(self, level: int, price: float, notional: float, seeded: bool) -> None:
        instrument = self.cache.instrument(self.instrument_id)
        quantity = instrument.make_qty(notional / price)
        if float(quantity) <= 0:
            return
        self.order_seq += 1
        position_id = PositionId(f"gridbot:{self.active_side}:level:{level}:cycle:{self.order_seq}")
        self.level_positions[level] = position_id
        side = OrderSide.BUY if self.active_side == "long" else OrderSide.SELL
        if seeded:
            order = self.order_factory.market(
                instrument_id=self.instrument_id,
                order_side=side,
                quantity=quantity,
                time_in_force=TimeInForce.GTC,
                client_order_id=ClientOrderId(f"gridbot-{self.order_seq}-L{level}-entry"),
                tags=["bot:gridbot", "role:entry", f"level:{level}", f"side:{self.active_side}", "seeded:true"],
            )
        else:
            order = self.order_factory.limit(
                instrument_id=self.instrument_id,
                order_side=side,
                quantity=quantity,
                price=instrument.make_price(price),
                time_in_force=TimeInForce.GTC,
                client_order_id=ClientOrderId(f"gridbot-{self.order_seq}-L{level}-entry"),
                tags=["bot:gridbot", "role:entry", f"level:{level}", f"side:{self.active_side}", "seeded:false"],
            )
        self.submit_order(order, position_id=position_id)

    def place_grid_exit(self, level: int, price: float, position_id: PositionId) -> None:
        instrument = self.cache.instrument(self.instrument_id)
        position = self.cache.position(position_id)
        if position is None or not position.is_open:
            return
        if str(position_id) in self.submitted_exit_positions:
            return
        self.order_seq += 1
        self.submitted_exit_positions.add(str(position_id))
        side = OrderSide.SELL if self.active_side == "long" else OrderSide.BUY
        order = self.order_factory.limit(
            instrument_id=self.instrument_id,
            order_side=side,
            quantity=instrument.make_qty(float(position.quantity)),
            price=instrument.make_price(price),
            time_in_force=TimeInForce.GTC,
            reduce_only=True,
            client_order_id=ClientOrderId(f"gridbot-{self.order_seq}-L{level}-exit"),
            tags=["bot:gridbot", "role:grid_exit", f"level:{level}", f"side:{self.active_side}"],
        )
        self.submit_order(order, position_id=position_id)

    def boundary_reason(self, bid: float, ask: float) -> str:
        if self.active_side == "long":
            if bid >= self.upper:
                return "upper_bound"
            if bid <= self.lower:
                return "lower_bound"
        elif self.active_side == "short":
            if ask >= self.upper:
                return "upper_bound"
            if ask <= self.lower:
                return "lower_bound"
        return ""

    def exit_grid(self, reason: str, ts_ns: int) -> None:
        self.events.append(
            {
                "kind": "executor_stop",
                "ts_event": ts_ns,
                "side": self.active_side,
                "reason": reason,
                "lower": round(self.lower, 8),
                "upper": round(self.upper, 8),
            }
        )
        self.cancel_all_orders(self.instrument_id)
        positions = self.cache.positions_open(instrument_id=self.instrument_id)
        for position in positions:
            if not position.is_open:
                continue
            self.order_seq += 1
            order_side = OrderSide.SELL if position.side == PositionSide.LONG else OrderSide.BUY
            order = self.order_factory.market(
                instrument_id=self.instrument_id,
                order_side=order_side,
                quantity=self.cache.instrument(self.instrument_id).make_qty(float(position.quantity)),
                time_in_force=TimeInForce.GTC,
                reduce_only=True,
                client_order_id=ClientOrderId(f"gridbot-{self.order_seq}-{reason}"),
                tags=["bot:gridbot", f"role:{reason}"],
            )
            self.submit_order(order, position_id=position.id)
        self.active = False
        self.active_side = ""
        self.level_positions.clear()
        self.submitted_exit_positions.clear()
        self.per_level_notional = 0.0

    def order_tags(self, client_order_id: ClientOrderId) -> dict[str, str]:
        order = self.cache.order(client_order_id)
        if order is None:
            return {}
        output: dict[str, str] = {}
        for tag in order.tags or []:
            if ":" in tag:
                key, value = tag.split(":", 1)
                output[key] = value
        return output


def main() -> None:
    args = parse_args()
    config = RunConfig(
        symbol=args.symbol,
        timeframe=args.timeframe,
        start=args.start,
        end=args.end,
        data_root=Path(args.data_root),
        quote_root=Path(args.quote_root),
        quotes=args.quotes,
        result_root=Path(args.result_root),
        candle_style=args.candle_style,
        candle_color=args.candle_color,
    )
    run_dir, timer = run_proof(config, ("trade", "grid"))
    print(json.dumps({"run_dir": str(run_dir), "timing_seconds": timer.values}, indent=2))


def run_proof(config: RunConfig, executor_kinds: tuple[str, ...]) -> tuple[Path, Timer]:
    timer = Timer()

    with timer.time("total"):
        with timer.time("load_data"):
            data = load_market_data(config)
        with timer.time("prepare_nautilus"):
            instrument = TestInstrumentProvider.btcusdt_binance()
            bar_type = BarType(
                instrument.id,
                BarSpecification(1, BarAggregation.HOUR, PriceType.LAST),
                AggregationSource.EXTERNAL,
            )
            bars = nautilus_bars(data.hourly, instrument, bar_type)
            quotes = load_quote_ticks(config, instrument) if "grid" in executor_kinds else []
        bots: dict[str, dict[str, Any]] = {}
        for executor_kind in executor_kinds:
            if executor_kind == "trade":
                bots["tradebot"] = run_bot("tradebot", TradeProofBot, trade_config(bar_type, instrument.id, data.signal_rows), bars, instrument, timer)
            elif executor_kind == "grid":
                bots["gridbot"] = run_bot(
                    "gridbot",
                    GridProofBot,
                    grid_config(bar_type, instrument.id, data.signal_rows, config.executor_config, close_at_ns=int(quotes[-1].ts_event)),
                    (bars, quotes),
                    instrument,
                    timer,
                    bar_execution=False,
                )
            else:
                raise RuntimeError(f"unsupported proof executor: {executor_kind}")
        with timer.time("write_outputs"):
            run_dir = write_outputs(config, data, bots, timer.values)

    timer.values["total"] = round(timer.values["total"], 6)
    update_timing_outputs(run_dir, timer.values)
    return run_dir, timer


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--symbol", default="BTCUSDT")
    parser.add_argument("--timeframe", default="1h", choices=["1h"])
    parser.add_argument("--start", default="2025-01-01")
    parser.add_argument("--end", default="2025-03-31")
    parser.add_argument("--data-root", default=str(DATA_ROOT))
    parser.add_argument("--quote-root", default=str(QUOTE_ROOT))
    parser.add_argument("--quotes", default="1s", choices=["1s", "10s", "1m"])
    parser.add_argument("--result-root", default=str(RESULT_ROOT))
    parser.add_argument("--chart-candle-style", "--candle-style", dest="candle_style", choices=["mt5-outline", "red-green"], default=DEFAULT_CANDLE_STYLE)
    parser.add_argument("--chart-candle-color", "--candle-color", dest="candle_color", default=DEFAULT_CANDLE_COLOR)
    return parser.parse_args()


@dataclass(frozen=True)
class MarketData:
    hourly: pl.DataFrame
    four_hour: pl.DataFrame
    signal_rows: tuple[dict[str, Any], ...]


def load_market_data(config: RunConfig) -> MarketData:
    hourly = load_candles(config, config.timeframe)
    four_hour = load_candles(config, "4h")
    if hourly.is_empty() or four_hour.is_empty():
        raise RuntimeError("no bars loaded from parquet")
    return MarketData(hourly=hourly, four_hour=four_hour, signal_rows=build_emacross_rows(hourly, four_hour))


def load_candles(config: RunConfig, timeframe: str) -> pl.DataFrame:
    files = parquet_files(config.data_root, config.symbol, timeframe, config.start, config.end)
    start_us = parse_date_us(config.start)
    end_us = parse_date_us(config.end)
    return (
        pl.scan_parquet([str(path) for path in files])
        .select("open_time_us", "close_time_us", "open", "high", "low", "close", "volume")
        .filter((pl.col("open_time_us") >= start_us) & (pl.col("open_time_us") < end_us))
        .with_columns(
            (pl.col("close_time_us") + 1).alias("event_ts_us"),
        )
        .sort("open_time_us")
        .select("open_time_us", "close_time_us", "event_ts_us", "open", "high", "low", "close", "volume")
        .collect()
    )


def parquet_files(data_root: Path, symbol: str, timeframe: str, start: str, end: str) -> list[Path]:
    folder = data_root / symbol / timeframe
    if not folder.exists():
        raise FileNotFoundError(f"missing parquet folder: {folder}")
    start_month = start[:7]
    end_month = end[:7]
    files = sorted(path for path in folder.glob("*.parquet") if start_month <= path.stem[-7:] <= end_month)
    if not files:
        raise FileNotFoundError(f"no {timeframe} parquet files for {symbol} between {start} and {end}")
    return files


def nautilus_bars(frame: pl.DataFrame, instrument: Any, bar_type: BarType) -> list[Bar]:
    bars = []
    for row in frame.iter_rows(named=True):
        ts_ns = int(row["event_ts_us"]) * 1000
        bars.append(
            Bar(
                bar_type,
                instrument.make_price(row["open"]),
                instrument.make_price(row["high"]),
                instrument.make_price(row["low"]),
                instrument.make_price(row["close"]),
                instrument.make_qty(row["volume"]),
                ts_ns,
                ts_ns,
            )
        )
    return bars


def load_quote_ticks(config: RunConfig, instrument: Any) -> list[QuoteTick]:
    folder = (config.quote_root / config.symbol / config.quotes).resolve()
    if not folder.exists():
        raise FileNotFoundError(f"missing Nautilus quote folder: {folder}")
    start_ns = parse_date_us(config.start) * 1000
    end_ns = parse_date_us(config.end) * 1000
    ticks = ParquetDataCatalog(str(folder)).quote_ticks(start=start_ns, end=end_ns)
    if not ticks:
        raise RuntimeError(f"no quote ticks loaded from {folder} for {instrument.id}")
    if ticks[0].instrument_id != instrument.id:
        raise RuntimeError(f"quote instrument mismatch: expected {instrument.id}, got {ticks[0].instrument_id}")
    return ticks


def trade_config(bar_type: BarType, instrument_id: InstrumentId, rows: tuple[dict[str, Any], ...]) -> TradeProofBotConfig:
    return TradeProofBotConfig(
        bot_name="tradebot",
        bar_type=bar_type,
        instrument_id=instrument_id,
        rows=rows,
        starting_balance=STARTING_BALANCE_USDT,
        risk_pct=2.0,
        strategy_id="tradebot-001",
    )


def grid_config(
    bar_type: BarType,
    instrument_id: InstrumentId,
    rows: tuple[dict[str, Any], ...],
    config: dict[str, Any] | None = None,
    close_at_ns: int | None = None,
) -> GridProofBotConfig:
    grid = config or {}
    return GridProofBotConfig(
        bot_name="gridbot",
        bar_type=bar_type,
        instrument_id=instrument_id,
        rows=rows,
        starting_balance=STARTING_BALANCE_USDT,
        investment=float(grid.get("investment", GRID_INVESTMENT_USDT)),
        upper_pct=float(grid.get("upper_pct", 5.0)),
        lower_pct=float(grid.get("lower_pct", 3.0)),
        levels=int(grid.get("levels", 11)),
        close_at_ns=close_at_ns,
        strategy_id="gridbot-001",
    )


def run_bot(
    name: str,
    bot_cls: type[Strategy],
    bot_config: EmaBotConfig,
    bars: list[Any] | tuple[list[Any], ...],
    instrument: Any,
    timer: Timer,
    *,
    bar_execution: bool = True,
) -> dict[str, Any]:
    with timer.time(f"backtest_{name}"):
        engine = BacktestEngine(BacktestEngineConfig(logging=LoggingConfig(bypass_logging=True), run_analysis=True))
        engine.add_venue(
            Venue("BINANCE"),
            OmsType.HEDGING,
            AccountType.MARGIN,
            [Money.from_str("10000 USDT")],
            bar_execution=bar_execution,
            trade_execution=False,
            use_position_ids=True,
        )
        engine.add_instrument(instrument)
        if isinstance(bars, tuple):
            for data in bars:
                engine.add_data(data)
        else:
            engine.add_data(bars)
        strategy = bot_cls(bot_config)
        engine.add_strategy(strategy)
        engine.run()
        output = export_bot(name, engine, getattr(strategy, "events", []))
        engine.dispose()
        return output


def export_bot(name: str, engine: BacktestEngine, events: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    events = events or []
    orders = [order_row(name, order) for order in engine.cache.orders()]
    positions = [position_row(name, position) for position in engine.cache.positions()]
    fills = []
    for position in engine.cache.positions():
        for event in position.events:
            if event.__class__.__name__ == "OrderFilled":
                fills.append(fill_row(name, event))
    orders.sort(key=lambda row: (row.get("ts_init") or 0, row["client_order_id"]))
    positions.sort(key=lambda row: (row.get("ts_opened") or 0, row["position_id"]))
    fills.sort(key=lambda row: (row.get("ts_event") or 0, row["client_order_id"]))
    botruns = botrun_rows(name, positions, orders, fills, events)
    stats = stats_row(name, positions, orders, fills, botruns)
    return {"stats": stats, "botruns": botruns, "positions": positions, "orders": orders, "fills": fills, "events": events}


def botrun_rows(bot: str, positions: list[dict[str, Any]], orders: list[dict[str, Any]], fills: list[dict[str, Any]], events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if events:
        return lifecycle_botruns(bot, positions, orders, fills, events)
    return position_botruns(bot, positions, orders, fills)


def lifecycle_botruns(bot: str, positions: list[dict[str, Any]], orders: list[dict[str, Any]], fills: list[dict[str, Any]], events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    starts = [row for row in sorted(events, key=lambda row: int(row.get("ts_event") or 0)) if row.get("kind") == "executor_start"]
    stops = [row for row in sorted(events, key=lambda row: int(row.get("ts_event") or 0)) if row.get("kind") == "executor_stop"]
    output = []
    stop_index = 0
    for index, start in enumerate(starts, start=1):
        start_ts = int(start.get("ts_event") or 0)
        while stop_index < len(stops) and int(stops[stop_index].get("ts_event") or 0) < start_ts:
            stop_index += 1
        stop = stops[stop_index] if stop_index < len(stops) else None
        if stop:
            stop_index += 1
        stop_ts = int(stop.get("ts_event") or 0) if stop else max((int(row.get("ts_event") or 0) for row in fills), default=start_ts)
        run_positions = rows_between(positions, "ts_opened", start_ts, stop_ts)
        run_orders = rows_between(orders, "ts_init", start_ts, stop_ts)
        run_fills = rows_between(fills, "ts_event", start_ts, stop_ts)
        pnl = sum(float(row["total_pnl"]) for row in run_positions if row["status"] == "closed")
        fees = sum(float(row["commission"]) for row in run_fills)
        output.append(botrun_row(bot, index, start_ts, stop_ts, str(start.get("side", "")), str((stop or {}).get("reason", "")), pnl, fees, run_positions, run_orders, run_fills))
    return output


def position_botruns(bot: str, positions: list[dict[str, Any]], orders: list[dict[str, Any]], fills: list[dict[str, Any]]) -> list[dict[str, Any]]:
    output = []
    orders_by_position: dict[str, list[dict[str, Any]]] = {}
    fills_by_position: dict[str, list[dict[str, Any]]] = {}
    for row in orders:
        orders_by_position.setdefault(row["position_id"], []).append(row)
    for row in fills:
        fills_by_position.setdefault(row["position_id"], []).append(row)
    for index, position in enumerate([row for row in positions if row["status"] == "closed"], start=1):
        position_id = position.get("position_id", "")
        run_orders = orders_by_position.get(position_id, [])
        run_fills = fills_by_position.get(position_id, [])
        fees = sum(float(row["commission"]) for row in run_fills)
        output.append(
            botrun_row(
                bot,
                index,
                int(position.get("ts_opened") or 0),
                int(position.get("ts_closed") or 0),
                position_botrun_side(position, run_orders),
                role_from_client_order_id(str(position.get("closing_order_id", ""))),
                float(position["total_pnl"]),
                fees,
                [position],
                run_orders,
                run_fills,
            )
        )
    return output


def position_botrun_side(position: dict[str, Any], orders: list[dict[str, Any]]) -> str:
    side = str(position.get("side", ""))
    if side in {"long", "short"}:
        return side
    for order in orders:
        tags = order_tag_map(order)
        if tags.get("role") == "entry" and tags.get("side") in {"long", "short"}:
            return str(tags["side"])
    return side


def rows_between(rows: list[dict[str, Any]], key: str, start_ts: int, stop_ts: int) -> list[dict[str, Any]]:
    return [row for row in rows if start_ts <= int(row.get(key) or 0) <= stop_ts]


def botrun_row(
    bot: str,
    index: int,
    start_ts: int,
    stop_ts: int,
    side: str,
    reason: str,
    pnl: float,
    fees: float,
    positions: list[dict[str, Any]],
    orders: list[dict[str, Any]],
    fills: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "bot": bot,
        "botrun_id": f"{botrun_label(bot)}-{index}",
        "side": side,
        "reason": reason,
        "ts_start": start_ts,
        "ts_stop": stop_ts,
        "pnl": round(pnl, 8),
        "fees": round(fees, 8),
        "positions": len(positions),
        "orders": len(orders),
        "fills": len(fills),
    }


def botrun_label(bot: str) -> str:
    return "botrun"


def order_row(bot: str, order: Any) -> dict[str, Any]:
    return {
        "bot": bot,
        "client_order_id": str(order.client_order_id),
        "venue_order_id": str(order.venue_order_id) if order.venue_order_id else "",
        "position_id": str(order.position_id) if order.position_id else "",
        "instrument_id": str(order.instrument_id),
        "side": order.side.name.lower(),
        "type": order.order_type.name.lower(),
        "status": order.status.name.lower(),
        "quantity": float(order.quantity),
        "filled_qty": float(order.filled_qty),
        "price": float(order.price) if getattr(order, "price", None) else 0.0,
        "avg_px": float(order.avg_px) if order.avg_px else 0.0,
        "tags_json": json.dumps(list(order.tags or [])),
        "ts_init": int(order.ts_init),
    }


def position_row(bot: str, position: Any) -> dict[str, Any]:
    position_id = str(position.id)
    return {
        "bot": bot,
        "position_id": position_id,
        "strategy_id": str(position.strategy_id),
        "instrument_id": str(position.instrument_id),
        "status": "closed" if position.is_closed else "open",
        "side": position_side(position_id, position.side.name.lower()),
        "quantity": float(position.quantity),
        "avg_px_open": float(position.avg_px_open),
        "avg_px_close": float(position.avg_px_close),
        "realized_pnl": money_value(position.realized_pnl),
        "total_pnl": money_value(position.realized_pnl),
        "opening_order_id": str(position.opening_order_id),
        "closing_order_id": str(position.closing_order_id) if position.closing_order_id else "",
        "ts_opened": int(position.ts_opened),
        "ts_closed": int(position.ts_closed),
        "duration_ns": int(position.duration_ns),
    }


def position_side(position_id: str, nautilus_side: str) -> str:
    if nautilus_side != "flat":
        return nautilus_side
    if ":long:" in position_id:
        return "long"
    if ":short:" in position_id:
        return "short"
    return nautilus_side


def fill_row(bot: str, event: Any) -> dict[str, Any]:
    return {
        "bot": bot,
        "client_order_id": str(event.client_order_id),
        "venue_order_id": str(event.venue_order_id),
        "position_id": str(event.position_id),
        "trade_id": str(event.trade_id),
        "side": event.order_side.name.lower(),
        "type": event.order_type.name.lower(),
        "last_qty": float(event.last_qty),
        "last_px": float(event.last_px),
        "commission": money_value(event.commission),
        "liquidity_side": event.liquidity_side.name.lower(),
        "ts_event": int(event.ts_event),
    }


def stats_row(bot: str, positions: list[dict[str, Any]], orders: list[dict[str, Any]], fills: list[dict[str, Any]], botruns: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    botruns = botruns or position_botruns(bot, positions, orders, fills)
    closed = [position for position in positions if position["status"] == "closed"]
    pnl_values = [float(row["pnl"]) for row in botruns]
    pnl = sum(pnl_values)
    bots = len(botruns)
    wins = sum(1 for value in pnl_values if value > 0)
    losses = sum(1 for value in pnl_values if value < 0)
    flats = sum(1 for value in pnl_values if value == 0)
    denominator = STARTING_BALANCE_USDT
    position_wins = sum(1 for position in closed if position["total_pnl"] >= 0)
    position_losses = sum(1 for position in closed if position["total_pnl"] < 0)
    win_values = [value for value in pnl_values if value > 0]
    loss_values = [value for value in pnl_values if value < 0]
    gross_profit = sum(win_values)
    gross_loss = abs(sum(loss_values))
    dd = drawdown_stats(pnl_values)
    long_stats = slice_stats(botruns, "long", lambda row: row.get("side") == "long")
    short_stats = slice_stats(botruns, "short", lambda row: row.get("side") == "short")
    return {
        "bot": bot,
        "starting_balance": STARTING_BALANCE_USDT,
        "net_pnl": round(pnl, 8),
        "net_pnl_pct": round(pnl / denominator * 100, 8),
        "expected_value": round(mean(pnl_values), 8) if pnl_values else 0.0,
        "gross_profit": round(gross_profit, 8),
        "gross_loss": round(gross_loss, 8),
        "botruns": bots,
        "bots": bots,
        "positions": len(positions),
        "closed_positions": len(closed),
        "orders": len(orders),
        "fills": len(fills),
        "canceled_orders": sum(1 for order in orders if str(order.get("status", "")).startswith("cancel")),
        "wins": wins,
        "losses": losses,
        "flats": flats,
        "win_rate": round(wins / (wins + losses) * 100, 8) if wins + losses else 0.0,
        "loss_rate": round(losses / (wins + losses) * 100, 8) if wins + losses else 0.0,
        "avg_pnl": round(mean(pnl_values), 8) if pnl_values else 0.0,
        "largest_pnl": round(max(pnl_values), 8) if pnl_values else 0.0,
        "smallest_pnl": round(min(pnl_values), 8) if pnl_values else 0.0,
        "avg_win": round(mean(win_values), 8) if win_values else 0.0,
        "largest_win": round(max(win_values), 8) if win_values else 0.0,
        "smallest_win": round(min(win_values), 8) if win_values else 0.0,
        "longest_win_streak": longest_streak(pnl_values, True),
        "avg_loss": round(mean(loss_values), 8) if loss_values else 0.0,
        "largest_loss": round(min(loss_values), 8) if loss_values else 0.0,
        "smallest_loss": round(max(loss_values), 8) if loss_values else 0.0,
        "longest_loss_streak": longest_streak(pnl_values, False),
        "position_wins": position_wins,
        "position_losses": position_losses,
        "position_win_rate": round(position_wins / len(closed) * 100, 8) if closed else 0.0,
        "profit_factor": round(gross_profit / gross_loss, 8) if gross_loss else None,
        "payoff_ratio": round((mean(win_values) if win_values else 0.0) / abs(mean(loss_values) if loss_values else 0.0), 8) if loss_values else None,
        "max_drawdown": dd["max_drawdown"],
        "max_drawdown_pct": dd["max_drawdown_pct"],
        "total_drawdown": dd["total_drawdown"],
        "avg_drawdown": dd["avg_drawdown"],
        "longest_drawdown_streak": dd["longest_drawdown_streak"],
        "recovery_factor": round(pnl / dd["max_drawdown"], 8) if dd["max_drawdown"] else None,
        "sharpe_per_bot": sharpe_values(pnl_values),
        "sharpe_ratio": sharpe_values(pnl_values),
        **long_stats,
        **short_stats,
    }


def max_drawdown(closed_positions: list[dict[str, Any]]) -> tuple[float, float]:
    return max_drawdown_values([float(position["total_pnl"]) for position in sorted(closed_positions, key=lambda row: row.get("ts_closed") or 0)])


def max_drawdown_values(values: list[float]) -> tuple[float, float]:
    dd = drawdown_stats(values)
    return dd["max_drawdown"], dd["max_drawdown_pct"]


def drawdown_stats(values: list[float]) -> dict[str, Any]:
    equity = STARTING_BALANCE_USDT
    peak = STARTING_BALANCE_USDT
    drawdowns = []
    current_streak = 0
    longest_streak = 0
    for value in values:
        equity += value
        peak = max(peak, equity)
        drawdown = max(0.0, peak - equity)
        drawdowns.append(drawdown)
        current_streak = current_streak + 1 if drawdown > 0 else 0
        longest_streak = max(longest_streak, current_streak)
    max_dd = max(drawdowns, default=0.0)
    positive = [value for value in drawdowns if value > 0]
    return {
        "max_drawdown": round(max_dd, 8),
        "max_drawdown_pct": round(max_dd / STARTING_BALANCE_USDT * 100, 8),
        "total_drawdown": round(sum(positive), 8),
        "avg_drawdown": round(mean(positive), 8) if positive else 0.0,
        "longest_drawdown_streak": longest_streak,
    }


def sharpe_per_bot(closed_positions: list[dict[str, Any]]) -> float:
    return sharpe_values([float(position["total_pnl"]) for position in closed_positions])


def sharpe_values(values: list[float]) -> float:
    returns = [value / STARTING_BALANCE_USDT for value in values]
    if len(returns) < 2:
        return 0.0
    volatility = stdev(returns)
    if volatility == 0:
        return 0.0
    return round(mean(returns) / volatility * sqrt(len(returns)), 8)


def longest_streak(values: list[float], winning: bool) -> int:
    best = 0
    current = 0
    for value in values:
        hit = value > 0 if winning else value < 0
        current = current + 1 if hit else 0
        best = max(best, current)
    return best


def slice_stats(botruns: list[dict[str, Any]], prefix: str, include: Any) -> dict[str, Any]:
    rows = [row for row in botruns if include(row)]
    values = [float(row["pnl"]) for row in rows]
    wins = [value for value in values if value > 0]
    losses = [value for value in values if value < 0]
    gross_profit = sum(wins)
    gross_loss = abs(sum(losses))
    dd = drawdown_stats(values)
    prefix = f"{prefix}_"
    return {
        f"{prefix}count": len(rows),
        f"{prefix}rate": round(len(rows) / len(botruns) * 100, 8) if botruns else 0.0,
        f"{prefix}wins": len(wins),
        f"{prefix}losses": len(losses),
        f"{prefix}win_rate": round(len(wins) / (len(wins) + len(losses)) * 100, 8) if wins or losses else 0.0,
        f"{prefix}net_pnl": round(sum(values), 8),
        f"{prefix}gross_profit": round(gross_profit, 8),
        f"{prefix}gross_loss": round(gross_loss, 8),
        f"{prefix}avg": round(mean(values), 8) if values else 0.0,
        f"{prefix}largest": round(max(values), 8) if values else 0.0,
        f"{prefix}smallest": round(min(values), 8) if values else 0.0,
        f"{prefix}profit_factor": round(gross_profit / gross_loss, 8) if gross_loss else None,
        f"{prefix}max_drawdown": dd["max_drawdown"],
        f"{prefix}avg_drawdown": dd["avg_drawdown"],
        f"{prefix}sharpe_ratio": sharpe_values(values),
        f"{prefix}streak": longest_slice_streak(botruns, include),
    }


def longest_slice_streak(botruns: list[dict[str, Any]], include: Any) -> int:
    best = 0
    current = 0
    for row in botruns:
        current = current + 1 if include(row) else 0
        best = max(best, current)
    return best


def write_outputs(config: RunConfig, data: MarketData, bots: dict[str, dict[str, Any]], timings: dict[str, float]) -> Path:
    prefix = f"{config.run_id}_" if config.run_id else ""
    run_dir = config.result_root / f"{prefix}{config.symbol.lower()}_{config.start}_{config.end}".replace(":", "")
    run_dir.mkdir(parents=True, exist_ok=True)
    payload = result_payload(config, data, bots, timings)
    (run_dir / "result.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    write_report_files(run_dir, payload)
    write_sqlite(run_dir / "result.sqlite3", bots, payload["stats"], timings)
    return run_dir


def write_report_files(run_dir: Path, payload: dict[str, Any]) -> None:
    if len(payload["bots"]) == 1:
        for path in run_dir.glob("report_*.html"):
            path.unlink()
    for filename, bot_name in report_file_plan(payload):
        (run_dir / filename).write_text(report_html(payload, bot_name), encoding="utf-8")


def report_file_plan(payload: dict[str, Any]) -> list[tuple[str, str]]:
    bot_names = list(payload["bots"])
    if not bot_names:
        return []
    if len(bot_names) == 1:
        return [("report.html", bot_names[0])]
    return [(f"report_{bot_name}.html", bot_name) for bot_name in bot_names] + [("report.html", bot_names[0])]


def result_payload(config: RunConfig, data: MarketData, bots: dict[str, dict[str, Any]], timings: dict[str, float]) -> dict[str, Any]:
    hourly = data.hourly.to_dicts()
    signals_by_ts = {int(row["event_ts_us"]): row for row in data.signal_rows}
    settings = chart_settings(config.candle_style, config.candle_color)
    grid = config.executor_config or {}
    signaler_items = signaler_chart_display(hourly, signals_by_ts, settings)
    return {
        "config": {
            "symbol": config.symbol,
            "timeframe": config.timeframe,
            "start": config.start,
            "end": config.end,
            "data_root": str(config.data_root),
            "quote_root": str(config.quote_root),
            "quotes": config.quotes,
            "starting_balance": STARTING_BALANCE_USDT,
            "tradebot_risk_pct": 2.0,
            "grid_levels": int(grid.get("levels", 11)),
            "grid_investment": float(grid.get("investment", GRID_INVESTMENT_USDT)),
            "grid_upper_pct": float(grid.get("upper_pct", 5.0)),
            "grid_lower_pct": float(grid.get("lower_pct", 3.0)),
            "chart_right_pad_bars": CHART_RIGHT_PAD_BARS,
            "chart_settings": settings,
        },
        "stats": {name: bot["stats"] for name, bot in bots.items()},
        "timing_seconds": timings,
        "chart": {
            "categories": chart_categories(hourly),
            "ohlcv": [
                {
                    "open": row["open"],
                    "high": row["high"],
                    "low": row["low"],
                    "close": row["close"],
                    "volume": row["volume"],
                    "open_time_us": row["open_time_us"],
                    "close_time_us": row["close_time_us"],
                    "event_ts_us": row["event_ts_us"],
                }
                for row in hourly
            ],
            "candles": [[row["open"], row["close"], row["low"], row["high"]] for row in hourly],
            "bots": {name: bot_display(bot, hourly, signaler_items) for name, bot in bots.items()},
        },
        "bots": bots,
    }


def chart_categories(hourly: list[dict[str, Any]]) -> list[str]:
    categories = [chart_time_us(int(row["open_time_us"])) for row in hourly]
    last_open_us = int(hourly[-1]["open_time_us"])
    categories.extend(chart_time((last_open_us + CHART_BAR_US * index) // 1000) for index in range(1, CHART_RIGHT_PAD_BARS + 1))
    return categories


def indicator_display(hourly: list[dict[str, Any]], signals_by_ts: dict[int, dict[str, Any]], settings: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {"name": "EMA 9", "style_name": "ema9", "data": [round_or_none(signals_by_ts[int(row["event_ts_us"])]["ema_9"]) for row in hourly]},
        {"name": "EMA 21", "style_name": "ema21", "data": [round_or_none(signals_by_ts[int(row["event_ts_us"])]["ema_21"]) for row in hourly]},
        {"name": "EMA 200 4h", "style_name": "ema200", "data": [round_or_none(signals_by_ts[int(row["event_ts_us"])]["ema_200_4h"]) for row in hourly]},
    ]


def signaler_chart_display(hourly: list[dict[str, Any]], signals_by_ts: dict[int, dict[str, Any]], settings: dict[str, Any]) -> list[dict[str, Any]]:
    items = [line_item(line["name"], line["data"], style_name=line["style_name"], smooth=True) for line in indicator_display(hourly, signals_by_ts, settings)]
    crosses = cross_markers(hourly, signals_by_ts)
    items.append(marker_item("Bull Cross", crosses, "bull_cross", "bull_cross"))
    items.append(marker_item("Bear Cross", crosses, "bear_cross", "bear_cross"))
    return items


def cross_markers(hourly: list[dict[str, Any]], signals_by_ts: dict[int, dict[str, Any]]) -> list[dict[str, Any]]:
    markers = []
    for index, row in enumerate(hourly):
        signal_row = signals_by_ts[int(row["event_ts_us"])]
        cross = signal_row.get("cross", "")
        if cross not in {"long", "short"}:
            continue
        ema_9 = signal_row["ema_9"]
        ema_21 = signal_row["ema_21"]
        if ema_9 is None or ema_21 is None:
            continue
        markers.append(
            {
                "name": "bull cross" if cross == "long" else "bear cross",
                "kind": "bull_cross" if cross == "long" else "bear_cross",
                "value": [index, round((float(ema_9) + float(ema_21)) / 2, 2)],
                "time": chart_time_us(int(row["open_time_us"])),
                "event_time": chart_time_us(int(row["event_ts_us"])),
            }
        )
    return markers


def bot_display(bot: dict[str, Any], hourly: list[dict[str, Any]], signaler_items: list[dict[str, Any]]) -> dict[str, Any]:
    timestamps = [int(row["open_time_us"]) for row in hourly]
    return {
        "positions": bot["positions"],
        "orders": bot["orders"],
        "fills": bot["fills"],
        "chart_display": [*signaler_items, *executor_chart_display(bot, timestamps)],
        "equity": equity_curve(bot, hourly),
    }


def executor_chart_display(bot: dict[str, Any], open_times_us: list[int]) -> list[dict[str, Any]]:
    signals = executor_signal_markers(bot, open_times_us)
    markers = order_markers(bot["fills"], open_times_us)
    items = overlay_items(chart_overlays(bot, open_times_us))
    items.append(marker_item("Bull Signal", signals, "bull", "bull_signal"))
    items.append(marker_item("Bear Signal", signals, "bear", "bear_signal"))
    items.append(marker_item("Entry", markers, "entry", "entry"))
    items.append(marker_item("Exit Profit", markers, "exit_profit", "exit_profit"))
    items.append(marker_item("Exit Loss", markers, "exit_loss", "exit_loss"))
    return items


def line_item(name: str, data: list[Any], *, style_name: str = "", smooth: bool = False) -> dict[str, Any]:
    item: dict[str, Any] = {"kind": "line", "name": name, "data": data, "smooth": smooth}
    if style_name:
        item["style_name"] = style_name
    return item


def marker_item(name: str, markers: list[dict[str, Any]], marker_kind: str, style_name: str) -> dict[str, Any]:
    return {
        "kind": "marker",
        "name": name,
        "style_name": style_name,
        "data": [row for row in markers if row["kind"] == marker_kind],
    }


def overlay_items(overlays: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    items = [
        {"kind": "box", "name": "Overlay Box", "points": box["points"], "style_name": box.get("style", "default")}
        for box in overlays["boxes"]
    ]
    items.extend(line_item("Overlay Line", line["points"], style_name=line.get("style", "default")) for line in overlays["lines"])
    return items


def executor_signal_markers(bot: dict[str, Any], open_times_us: list[int]) -> list[dict[str, Any]]:
    if bot["stats"]["bot"] == "gridbot":
        return grid_signal_markers(bot, open_times_us)
    if bot["stats"]["bot"] == "tradebot":
        return trade_signal_markers(bot, open_times_us)
    return []


def grid_signal_markers(bot: dict[str, Any], open_times_us: list[int]) -> list[dict[str, Any]]:
    markers = []
    for row in bot.get("events", []):
        if row.get("kind") != "executor_start":
            continue
        side = str(row.get("side", ""))
        if side not in {"long", "short"}:
            continue
        ts_us = int(row["ts_event"]) // 1000
        price = float(row.get("entry") or (float(row.get("upper", 0)) + float(row.get("lower", 0))) / 2)
        markers.append(executor_signal_marker(side, bucket_index(open_times_us, ts_us), price, ts_us))
    return markers


def trade_signal_markers(bot: dict[str, Any], open_times_us: list[int]) -> list[dict[str, Any]]:
    markers = []
    for row in bot["orders"]:
        tags = order_tag_map(row)
        if tags.get("role") != "entry" or not tags.get("signal"):
            continue
        side = tags.get("side", "")
        if side not in {"long", "short"}:
            continue
        ts_us = int(row["ts_init"]) // 1000
        price = tag_float(tags, "entry") or float(row.get("price") or 0)
        markers.append(executor_signal_marker(side, bucket_index(open_times_us, ts_us), price, ts_us))
    return markers


def executor_signal_marker(side: str, index: int, price: float, ts_us: int) -> dict[str, Any]:
    return {
        "name": "bull signal" if side == "long" else "bear signal",
        "kind": "bull" if side == "long" else "bear",
        "value": [index, round(price, 2)],
        "reason": f"executor_{side}",
        "time": chart_time_us(ts_us),
    }


def chart_overlays(bot: dict[str, Any], open_times_us: list[int]) -> dict[str, list[dict[str, Any]]]:
    if bot["stats"]["bot"] == "tradebot":
        return trade_overlays(bot, open_times_us)
    if bot["stats"]["bot"] != "gridbot":
        return empty_overlays()
    return grid_overlays(bot, open_times_us)


def empty_overlays() -> dict[str, list[dict[str, Any]]]:
    return {"boxes": [], "lines": []}


def trade_overlays(bot: dict[str, Any], open_times_us: list[int]) -> dict[str, list[dict[str, Any]]]:
    boxes = []
    lines = []
    orders_by_position = {row["position_id"]: row for row in bot["orders"] if order_tag_map(row).get("role") == "entry"}
    for position in bot["positions"]:
        if position["status"] != "closed":
            continue
        entry_order = orders_by_position.get(position["position_id"])
        if entry_order is None:
            continue
        tags = order_tag_map(entry_order)
        side = tags.get("side", position.get("side", ""))
        entry = tag_float(tags, "entry")
        tp = tag_float(tags, "tp")
        sl = tag_float(tags, "sl")
        if entry <= 0 or tp <= 0 or sl <= 0:
            continue
        start_index = bucket_index(open_times_us, int(position["ts_opened"]) // 1000)
        end_index = bucket_index(open_times_us, int(position["ts_closed"]) // 1000)
        boxes.append({"style": side if side in {"long", "short"} else "default", "points": box_points(start_index, end_index, min(tp, sl), max(tp, sl))})
        lines.append({"style": "entry", "points": [[start_index, entry], [end_index, entry]]})
    return {"boxes": boxes, "lines": lines}


def grid_overlays(bot: dict[str, Any], open_times_us: list[int]) -> dict[str, list[dict[str, Any]]]:
    events = sorted(bot.get("events", []), key=lambda row: int(row.get("ts_event") or 0))
    boxes = []
    lines = []
    starts = [row for row in events if row.get("kind") == "executor_start"]
    stops = [row for row in events if row.get("kind") == "executor_stop"]
    fallback_ns = max((int(row.get("ts_init") or 0) for row in bot["orders"]), default=0)
    for index, start in enumerate(starts):
        start_ns = int(start["ts_event"])
        next_start_ns = int(starts[index + 1]["ts_event"]) if index + 1 < len(starts) else None
        stop_ns = next((int(row["ts_event"]) for row in stops if int(row["ts_event"]) > start_ns and (next_start_ns is None or int(row["ts_event"]) <= next_start_ns)), None)
        end_ns = stop_ns or next_start_ns or fallback_ns or start_ns
        side = str(start.get("side", ""))
        levels = [round(float(level), 2) for level in start.get("levels", [])]
        if len(levels) < 2:
            continue
        start_index = bucket_index(open_times_us, start_ns // 1000)
        end_index = bucket_index(open_times_us, end_ns // 1000)
        style = side if side in {"long", "short"} else "default"
        boxes.append({"style": style, "points": box_points(start_index, end_index, min(levels), max(levels))})
        lines.extend({"style": style, "points": [[start_index, level], [end_index, level]]} for level in levels)
    return {"boxes": boxes, "lines": lines}


def tag_float(tags: dict[str, str], key: str) -> float:
    try:
        return float(tags.get(key, "0") or 0)
    except ValueError:
        return 0.0


def box_points(start_index: int, end_index: int, lower: float, upper: float) -> list[list[float]]:
    return [[start_index, lower], [end_index, lower], [end_index, upper], [start_index, upper], [start_index, lower]]


def order_tag_map(row: dict[str, Any]) -> dict[str, str]:
    output: dict[str, str] = {}
    for tag in json.loads(row.get("tags_json") or "[]"):
        if ":" in tag:
            key, value = tag.split(":", 1)
            output[key] = value
    return output


def order_markers(fills: list[dict[str, Any]], timestamps: list[int]) -> list[dict[str, Any]]:
    markers = []
    pnl_by_position = fill_pnl_by_position(fills)
    for fill in fills:
        ts_ms = fill["ts_event"] // 1_000_000
        index = bucket_index(timestamps, ts_ms * 1000)
        role = role_from_client_order_id(fill["client_order_id"])
        markers.append(
            {
                "name": role,
                "kind": fill_marker_kind(role, pnl_by_position.get(fill["position_id"], 0.0)),
                "value": [index, fill["last_px"]],
                "position_id": fill["position_id"],
                "client_order_id": fill["client_order_id"],
                "side": fill["side"],
                "time": chart_time(ts_ms),
            }
        )
    return markers


def fill_marker_kind(role: str, pnl: float) -> str:
    if role == "entry":
        return "entry"
    return "exit_profit" if pnl >= 0 else "exit_loss"


def fill_pnl_by_position(fills: list[dict[str, Any]]) -> dict[str, float]:
    output: dict[str, float] = {}
    for fill in fills:
        qty = float(fill["last_qty"])
        px = float(fill["last_px"])
        commission = float(fill["commission"])
        pnl = qty * px - commission if fill["side"] == "sell" else -qty * px - commission
        output[fill["position_id"]] = output.get(fill["position_id"], 0.0) + pnl
    return output


def equity_curve(bot: dict[str, Any], hourly: list[dict[str, Any]]) -> dict[str, list[float]]:
    fills = sorted(bot["fills"], key=lambda row: row["ts_event"])
    closed_positions = sorted(
        [row for row in bot["positions"] if row["status"] == "closed" and row["ts_closed"]],
        key=lambda row: row["ts_closed"],
    )
    balance = STARTING_BALANCE_USDT
    cash = STARTING_BALANCE_USDT
    quantity = 0.0
    fill_index = 0
    position_index = 0
    realized = 0.0
    balance_values: list[float] = []
    equity_values: list[float] = []
    for row in hourly:
        ts_ns = int(row["event_ts_us"]) * 1000
        while fill_index < len(fills) and fills[fill_index]["ts_event"] <= ts_ns:
            fill = fills[fill_index]
            qty = float(fill["last_qty"])
            px = float(fill["last_px"])
            commission = float(fill["commission"])
            if fill["side"] == "buy":
                quantity += qty
                cash -= qty * px + commission
            else:
                quantity -= qty
                cash += qty * px - commission
            fill_index += 1
        while position_index < len(closed_positions) and closed_positions[position_index]["ts_closed"] <= ts_ns:
            realized += float(closed_positions[position_index]["total_pnl"])
            balance = STARTING_BALANCE_USDT + realized
            position_index += 1
        balance_values.append(round(balance, 8))
        equity_values.append(round(cash + quantity * float(row["close"]), 8))
    return {"balance": balance_values, "equity": equity_values}


def report_links_html(payload: dict[str, Any], bot_name: str) -> str:
    labels = {"gridbot": "GridBot", "tradebot": "TradeBot"}
    links = [(bot, labels.get(bot, bot)) for bot in payload["bots"]]
    return " ".join(
        f'<a class="report-link {"active" if bot == bot_name else ""}" href="report_{bot}.html">{label}</a>'
        for bot, label in links
    )


def metric_tone(value: float) -> str:
    if value > 0:
        return "positive"
    if value < 0:
        return "negative"
    return ""


def duration_days(start: str, end: str) -> str:
    days = (datetime.fromisoformat(end) - datetime.fromisoformat(start)).days
    return f"{days:,} days"


def summary_row(label: str, value: str, tone: str = "") -> str:
    return f'<div class="summary-row"><span class="summary-label">{label}</span><span class="summary-value {tone}">{value}</span></div>'


def summary_card(title: str, rows: list[tuple[str, str, str]]) -> str:
    body = "".join(summary_row(label, value, tone) for label, value, tone in rows)
    return f'<div class="summary-card"><div class="summary-title">{title}</div>{body}</div>'


def summary_cards_html(payload: dict[str, Any], bot_name: str) -> str:
    stats = payload["stats"][bot_name]
    botruns = max(int(stats.get("botruns", stats.get("bots", stats["closed_positions"]))), 0)
    orders = max(int(stats["orders"]), 0)
    fills = max(int(stats["fills"]), 0)
    profit_factor = stats.get("profit_factor")
    recovery_factor = stats.get("recovery_factor")
    payoff_ratio = stats.get("payoff_ratio")
    pnl_tone = metric_tone(float(stats["net_pnl"]))
    return '<div class="summary-grid">' + "".join(
        [
            summary_card(
                "Info",
                [
                    ("Bot", bot_name, ""),
                    ("Symbol", payload["config"]["symbol"], ""),
                    ("Window", f'{payload["config"]["start"]} -> {payload["config"]["end"]}', ""),
                    ("Duration", duration_days(payload["config"]["start"], payload["config"]["end"]), ""),
                    ("Candles", f'{len(payload["chart"]["ohlcv"]):,}', ""),
                ],
            ),
            summary_card(
                "Statistics",
                [
                    ("Botruns", f'{botruns:,}', ""),
                    ("Positions", f'{stats["positions"]:,}', ""),
                    ("Orders", f'{orders:,}', ""),
                    ("Fills", f'{fills:,}', ""),
                    ("Cancellations", f'{int(stats.get("canceled_orders", 0)):,}', ""),
                ],
            ),
            summary_card(
                "Performance",
                [
                    ("Net Profit", f'{float(stats["net_pnl"]):,.2f}', pnl_tone),
                    ("Gross Profit", f'{float(stats.get("gross_profit", 0.0)):,.2f}', "positive"),
                    ("Gross Loss", f'{float(stats.get("gross_loss", 0.0)):,.2f}', "negative"),
                    ("Expected Value", f'{float(stats.get("expected_value", stats.get("avg_pnl", 0.0))):,.2f}', metric_tone(float(stats.get("expected_value", stats.get("avg_pnl", 0.0))))),
                    ("Profit Factor", f"{float(profit_factor):.2f}" if profit_factor is not None else "n/a", ""),
                    ("Sharpe Ratio", f'{float(stats.get("sharpe_ratio", stats.get("sharpe_per_bot", 0.0))):.2f}', metric_tone(float(stats.get("sharpe_ratio", stats.get("sharpe_per_bot", 0.0))))),
                    ("Recovery Factor", f"{float(recovery_factor):.2f}" if recovery_factor is not None else "n/a", ""),
                ],
            ),
            summary_card(
                "Win/Loss",
                [
                    ("Win %", f'{stats["win_rate"]:.2f}%', metric_tone(float(stats["win_rate"]) - 50)),
                    ("Loss %", f'{float(stats.get("loss_rate", 100 - stats["win_rate"])):.2f}%', "negative"),
                    ("Wins", f'{stats["wins"]:,}', "positive"),
                    ("Losses", f'{stats["losses"]:,}', "negative"),
                    ("Flats", f'{int(stats.get("flats", 0)):,}', ""),
                    ("Payoff Ratio", f"{float(payoff_ratio):.2f}" if payoff_ratio is not None else "n/a", ""),
                ],
            ),
            summary_card(
                "Wins",
                [
                    ("Wins", f'{stats["wins"]:,}', "positive"),
                    ("Net Profit", f'{float(stats.get("gross_profit", 0.0)):,.2f}', "positive"),
                    ("Average Win Size", f'{float(stats.get("avg_win", 0.0)):,.2f}', "positive"),
                    ("Largest Win Size", f'{float(stats.get("largest_win", 0.0)):,.2f}', "positive"),
                    ("Smallest Win Size", f'{float(stats.get("smallest_win", 0.0)):,.2f}', "positive"),
                    ("Longest Win Streak", f'{int(stats.get("longest_win_streak", 0)):,}', "positive"),
                ],
            ),
            summary_card(
                "Losses",
                [
                    ("Losses", f'{stats["losses"]:,}', "negative"),
                    ("Net Loss", f'{float(stats.get("gross_loss", 0.0)):,.2f}', "negative"),
                    ("Average Loss Size", f'{float(stats.get("avg_loss", 0.0)):,.2f}', "negative"),
                    ("Largest Loss Size", f'{float(stats.get("largest_loss", 0.0)):,.2f}', "negative"),
                    ("Smallest Loss Size", f'{float(stats.get("smallest_loss", 0.0)):,.2f}', "negative"),
                    ("Longest Loss Streak", f'{int(stats.get("longest_loss_streak", 0)):,}', "negative"),
                ],
            ),
            summary_card(
                "Long",
                [
                    ("Longs", f'{int(stats.get("long_count", 0)):,}', ""),
                    ("Win %", f'{float(stats.get("long_win_rate", 0.0)):.2f}%', metric_tone(float(stats.get("long_win_rate", 0.0)) - 50)),
                    ("Net Profit", f'{float(stats.get("long_net_pnl", 0.0)):,.2f}', metric_tone(float(stats.get("long_net_pnl", 0.0)))),
                    ("Average Profit", f'{float(stats.get("long_avg", 0.0)):,.2f}', metric_tone(float(stats.get("long_avg", 0.0)))),
                    ("Max DD", f'{float(stats.get("long_max_drawdown", 0.0)):,.2f}', "negative" if float(stats.get("long_max_drawdown", 0.0)) > 0 else ""),
                    ("Profit Factor", f'{float(stats["long_profit_factor"]):.2f}' if stats.get("long_profit_factor") is not None else "n/a", ""),
                    ("Sharpe Ratio", f'{float(stats.get("long_sharpe_ratio", 0.0)):.2f}', metric_tone(float(stats.get("long_sharpe_ratio", 0.0)))),
                ],
            ),
            summary_card(
                "Short",
                [
                    ("Shorts", f'{int(stats.get("short_count", 0)):,}', ""),
                    ("Win %", f'{float(stats.get("short_win_rate", 0.0)):.2f}%', metric_tone(float(stats.get("short_win_rate", 0.0)) - 50)),
                    ("Net Profit", f'{float(stats.get("short_net_pnl", 0.0)):,.2f}', metric_tone(float(stats.get("short_net_pnl", 0.0)))),
                    ("Average Profit", f'{float(stats.get("short_avg", 0.0)):,.2f}', metric_tone(float(stats.get("short_avg", 0.0)))),
                    ("Max DD", f'{float(stats.get("short_max_drawdown", 0.0)):,.2f}', "negative" if float(stats.get("short_max_drawdown", 0.0)) > 0 else ""),
                    ("Profit Factor", f'{float(stats["short_profit_factor"]):.2f}' if stats.get("short_profit_factor") is not None else "n/a", ""),
                    ("Sharpe Ratio", f'{float(stats.get("short_sharpe_ratio", 0.0)):.2f}', metric_tone(float(stats.get("short_sharpe_ratio", 0.0)))),
                ],
            ),
            summary_card(
                "Drawdown",
                [
                    ("Max Drawdown", f'{float(stats.get("max_drawdown", 0.0)):,.2f}', "negative" if float(stats.get("max_drawdown", 0.0)) > 0 else ""),
                    ("Max DD %", f'{float(stats.get("max_drawdown_pct", 0.0)):.4f}%', "negative" if float(stats.get("max_drawdown_pct", 0.0)) > 0 else ""),
                    ("Total DD", f'{float(stats.get("total_drawdown", 0.0)):,.2f}', "negative" if float(stats.get("total_drawdown", 0.0)) > 0 else ""),
                    ("Average DD", f'{float(stats.get("avg_drawdown", 0.0)):,.2f}', "negative" if float(stats.get("avg_drawdown", 0.0)) > 0 else ""),
                    ("Longest DD Streak", f'{int(stats.get("longest_drawdown_streak", 0)):,}', "negative" if int(stats.get("longest_drawdown_streak", 0)) > 0 else ""),
                ],
            ),
        ]
    ) + "</div>"


def chart_legend_html(payload: dict[str, Any], bot_name: str) -> str:
    settings = payload["config"]["chart_settings"]
    items = [
        (payload["config"]["symbol"], settings["candles"]["upColor"], "swatch"),
        ("Volume", settings["volume"]["upColor"], "swatch"),
        ("EMA 9", settings["indicators"]["ema9Color"], "line"),
        ("EMA 21", settings["indicators"]["ema21Color"], "line"),
        ("EMA 200 4h", settings["indicators"]["ema200Color"], "line"),
        ("Bull Cross", settings["signals"]["bullColor"], "dot"),
        ("Bear Cross", settings["signals"]["bearColor"], "dot"),
        ("Bull Signal", settings["signals"]["bullColor"], "arrow-up"),
        ("Bear Signal", settings["signals"]["bearColor"], "arrow-down"),
        ("Entry", settings["fills"]["entryColor"], "dot"),
        ("Exit Profit", settings["fills"]["exitProfitColor"], "dot"),
        ("Exit Loss", settings["fills"]["exitLossColor"], "dot"),
        ("Equity", settings["equity"]["aboveColor"], "line"),
    ]
    return '<div class="chart-legend">' + "".join(
        f'<span class="chart-legend-item"><span class="chart-legend-{kind}" style="--legend-color:{color}"></span><span>{label}</span></span>'
        for label, color, kind in items
    ) + "</div>"


def initial_readout_html(payload: dict[str, Any]) -> str:
    row = payload["chart"]["ohlcv"][-1]
    when = chart_time_us(int(row["open_time_us"]))
    tone = "is-up" if float(row["close"]) >= float(row["open"]) else "is-down"
    return "".join(
        [
            f'<span class="readout-symbol">{payload["config"]["symbol"]} 1h</span>',
            f"<span>{when}</span>",
            f'<span><span class="readout-key">O</span> {float(row["open"]):,.2f}</span>',
            f'<span><span class="readout-key">H</span> {float(row["high"]):,.2f}</span>',
            f'<span><span class="readout-key">L</span> {float(row["low"]):,.2f}</span>',
            f'<span><span class="readout-key">C</span> <span class="{tone}">{float(row["close"]):,.2f}</span></span>',
            f'<span><span class="readout-key">V</span> {float(row["volume"]):,.2f}</span>',
        ]
    )


def table_cell(value: Any, cls: str = "") -> str:
    klass = f' class="{cls}"' if cls else ""
    return f"<td{klass}>{escape(str(value))}</td>"


def bot_number(bot_name: str, position_id: str, index: int) -> str:
    if bot_name == "tradebot" and position_id.startswith("tradebot:"):
        return position_id.split(":", 1)[1]
    return str(index + 1)


def ns_time(value: Any) -> str:
    if value in {None, ""}:
        return ""
    return chart_time(int(value) // 1_000_000)


def role_from_tags(tags_json: str) -> str:
    try:
        tags = json.loads(tags_json)
    except json.JSONDecodeError:
        return ""
    for tag in tags:
        if isinstance(tag, str) and tag.startswith("role:"):
            return tag.split(":", 1)[1]
    return ""


def report_tabs_html(payload: dict[str, Any], bot_name: str) -> str:
    return f"""
<section class="tabs">
  <div class="tab-buttons">
    <button class="tab-button active" data-tab="bots">Bots</button>
    <button class="tab-button" data-tab="orders">Orders</button>
    <button class="tab-button" data-tab="config">Config</button>
  </div>
  <div class="tab-pane active" data-tab-panel="bots">{bots_table_html(payload, bot_name)}</div>
  <div class="tab-pane" data-tab-panel="orders">{orders_table_html(payload, bot_name)}</div>
  <div class="tab-pane" data-tab-panel="config">{config_table_html(payload, bot_name)}</div>
</section>"""


def bots_table_html(payload: dict[str, Any], bot_name: str) -> str:
    positions = sorted(payload["bots"][bot_name]["positions"], key=lambda row: row.get("ts_opened") or 0)
    rows = []
    for index, row in enumerate(positions):
        pnl = float(row["total_pnl"])
        rows.append(
            "<tr>"
            + table_cell(bot_number(bot_name, row["position_id"], index))
            + table_cell(row["position_id"])
            + table_cell(row["status"])
            + table_cell(row["side"])
            + table_cell(f'{float(row["avg_px_open"]):,.2f}')
            + table_cell(f'{float(row["avg_px_close"]):,.2f}' if row["avg_px_close"] is not None else "")
            + table_cell(f"{pnl:,.2f}", metric_tone(pnl))
            + table_cell("profitable" if pnl >= 0 else "loss", metric_tone(pnl))
            + table_cell(ns_time(row.get("ts_opened")))
            + table_cell(ns_time(row.get("ts_closed")))
            + "</tr>"
        )
    return table_html(["bot", "position", "status", "side", "open", "close", "pnl", "outcome", "opened", "closed"], rows)


def orders_table_html(payload: dict[str, Any], bot_name: str) -> str:
    orders = sorted(payload["bots"][bot_name]["orders"], key=lambda row: row.get("ts_init") or 0)
    rows = []
    for row in orders:
        rows.append(
            "<tr>"
            + table_cell(row["client_order_id"])
            + table_cell(row["position_id"])
            + table_cell(role_from_tags(row.get("tags_json", "")))
            + table_cell(row["side"])
            + table_cell(row["type"])
            + table_cell(row["status"])
            + table_cell(f'{float(row["quantity"]):,.6f}')
            + table_cell(f'{float(row["filled_qty"]):,.6f}')
            + table_cell(f'{float(row["avg_px"]):,.2f}' if row["avg_px"] is not None else "")
            + table_cell(ns_time(row.get("ts_init")))
            + "</tr>"
        )
    return table_html(["order", "position", "role", "side", "type", "status", "qty", "filled", "avg px", "time"], rows)


def config_table_html(payload: dict[str, Any], bot_name: str) -> str:
    rows = []
    for key, value in flatten_config(payload["config"]).items():
        rows.append("<tr>" + table_cell(key) + table_cell(value) + "</tr>")
    rows.append("<tr>" + table_cell("selected_bot") + table_cell(bot_name) + "</tr>")
    return table_html(["key", "value"], rows)


def flatten_config(config: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    rows: dict[str, Any] = {}
    for key, value in config.items():
        name = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict):
            rows.update(flatten_config(value, name))
        else:
            rows[name] = value
    return rows


def table_html(headers: list[str], rows: list[str]) -> str:
    header_html = "".join(f"<th>{escape(header)}</th>" for header in headers)
    return f'<div class="table-wrap"><table><thead><tr>{header_html}</tr></thead><tbody>{"".join(rows)}</tbody></table></div>'


def report_html(payload: dict[str, Any], bot_name: str) -> str:
    chart_json = json.dumps(payload, separators=(",", ":")).replace("</", "<\\/")
    bot_title = "GridBot" if bot_name == "gridbot" else "TradeBot"
    html = """<!doctype html>
<html>
<head>
  <meta charset="utf-8">
  <title>nuubot2 Nautilus proof - __BOT_TITLE__</title>
  <script src="https://cdn.jsdelivr.net/npm/echarts@6.0.0/dist/echarts.min.js"></script>
  <style>
    body { margin: 0; background: #101318; color: #d1d5db; font-family: Segoe UI, Arial, sans-serif; }
    main { padding: 14px 16px 20px; }
    h1 { margin: 0; font-size: 22px; font-weight: 650; color: #e5e7eb; }
    .topline { display: flex; align-items: center; justify-content: space-between; gap: 14px; margin-bottom: 10px; }
    .report-links { display: flex; gap: 8px; }
    .report-link { color: #9ca3af; text-decoration: none; border: 1px solid #2b313c; border-radius: 6px; padding: 5px 10px; font-size: 12px; }
    .report-link.active { color: #f8fafc; background: #1f2937; border-color: #4b5563; }
    .summary-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap: 10px; margin: 12px 0 12px; }
    .summary-card { border: 1px solid #2b313c; border-radius: 6px; padding: 10px 12px; background: rgba(31,41,55,.28); }
    .summary-title { font-size: 12px; font-weight: 700; color: #e5e7eb; margin-bottom: 8px; }
    .summary-row { display: grid; grid-template-columns: minmax(88px, 1fr) auto; gap: 10px; font-size: 12px; line-height: 1.65; }
    .summary-label { color: #7d8594; }
    .summary-value { color: #e5e7eb; font-weight: 650; text-align: right; }
    .summary-value.positive { color: #22c55e; }
    .summary-value.negative { color: #ef4444; }
    .positive { color: #22c55e; }
    .negative { color: #ef4444; }
    .chart-toolbar { display: flex; justify-content: space-between; align-items: flex-start; gap: 14px; margin: 8px 0 2px; }
    .chart-legend { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 10px; color: #cbd5e1; font-size: 12px; max-width: 58%; }
    .chart-legend-item { display: inline-flex; align-items: center; gap: 5px; white-space: nowrap; }
    .chart-legend-swatch { width: 24px; height: 12px; border-radius: 3px; background: var(--legend-color); border: 1px solid rgba(255,255,255,.28); }
    .chart-legend-line { width: 24px; height: 0; border-top: 2px solid var(--legend-color); }
    .chart-legend-dot { width: 12px; height: 12px; border-radius: 999px; background: transparent; border: 2px solid var(--legend-color); }
    .chart-legend-diamond { width: 12px; height: 12px; transform: rotate(45deg); background: var(--legend-color); }
    .chart-shell { position: relative; height: 900px; }
    #chart { height: 900px; }
    #chart-readout {
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
      align-items: center;
      font-size: 12px;
      color: #cbd5e1;
      pointer-events: none;
      white-space: nowrap;
      min-height: 28px;
    }
    .readout-symbol { color: #e5e7eb; font-weight: 650; }
    .readout-key { color: #7d8594; }
    .is-up { color: #22c55e; }
    .is-down { color: #ef4444; }
    .tabs { margin-top: 14px; border-top: 1px solid #2b313c; padding-top: 12px; }
    .tab-buttons { display: flex; gap: 6px; margin-bottom: 10px; }
    .tab-button { border: 1px solid #2b313c; border-radius: 6px; background: transparent; color: #9ca3af; padding: 6px 10px; cursor: pointer; }
    .tab-button.active { color: #f8fafc; background: #1f2937; border-color: #4b5563; }
    .tab-pane { display: none; }
    .tab-pane.active { display: block; }
    .table-wrap { overflow-x: auto; }
    table { border-collapse: collapse; width: 100%; margin-top: 14px; font-size: 13px; }
    th, td { border-bottom: 1px solid #2b313c; padding: 6px 8px; text-align: right; }
    th:first-child, td:first-child { text-align: left; }
  </style>
</head>
<body>
<main>
  <div class="topline"><h1>nuubot2 Nautilus Proof - __BOT_TITLE__</h1><div class="report-links">__REPORT_LINKS__</div></div>
  __SUMMARY_CARDS__
  <div class="chart-toolbar">
    <div id="chart-readout">__INITIAL_READOUT__</div>
    __CHART_LEGEND__
  </div>
  <div class="chart-shell">
    <div id="chart"></div>
  </div>
  __REPORT_TABS__
</main>
<script>
const payload = __CHART_JSON__;
const c = payload.chart;
const botName = "__BOT_NAME__";
const bot = c.bots[botName];
const chartItems = bot.chart_display || [];
const chartSettings = payload.config.chart_settings;
const chartReadout = document.getElementById("chart-readout");

function fmtPrice(value) {
  return Number(value).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function fmtVolume(value) {
  const number = Number(value);
  if (!Number.isFinite(number)) return "";
  if (Math.abs(number) >= 1e9) return `${(number / 1e9).toFixed(2)}B`;
  if (Math.abs(number) >= 1e6) return `${(number / 1e6).toFixed(2)}M`;
  if (Math.abs(number) >= 1e3) return `${(number / 1e3).toFixed(2)}K`;
  return number.toFixed(2);
}

function chart_index(params) {
  const rows = Array.isArray(params) ? params : [params];
  const row = rows.find((item) => item && item.seriesType === "candlestick") || rows.find((item) => item && item.dataIndex != null);
  const index = row ? Number(row.dataIndex) : c.ohlcv.length - 1;
  return Number.isFinite(index) ? Math.max(0, Math.min(c.ohlcv.length - 1, index)) : c.ohlcv.length - 1;
}

function chart_axis_time(value, index) {
  const tick = chart_axis_tick(value);
  if (!tick) return String(value || "");
  const previous = Number(index) > 0 ? chart_axis_tick(c.categories[Number(index) - 1]) : null;
  const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  if (previous && tick.year !== previous.year) return tick.year;
  if (!previous || tick.month !== previous.month || tick.day === "01") return months[Number(tick.month) - 1];
  if (tick.date !== previous.date) return String(Number(tick.day));
  return tick.time;
}

function chart_axis_tick(value) {
  const text = String(value || "");
  const parts = text.split(" ");
  if (parts.length !== 2) return null;
  const date = parts[0].split("-");
  if (date.length !== 3) return null;
  return { year: date[0], month: date[1], day: date[2], date: parts[0], time: parts[1] };
}

function readout_part(key, value, cls = "") {
  return `<span><span class="readout-key">${key}</span> <span class="${cls}">${value}</span></span>`;
}

function chart_update_readout(index) {
  const row = c.ohlcv[index];
  if (!row) return;
  const change = Number(row.close) - Number(row.open);
  const cls = change >= 0 ? "is-up" : "is-down";
  chartReadout.innerHTML = [
    `<span class="readout-symbol">${payload.config.symbol} 1h</span>`,
    `<span>${c.categories[index]}</span>`,
    readout_part("O", fmtPrice(row.open)),
    readout_part("H", fmtPrice(row.high)),
    readout_part("L", fmtPrice(row.low)),
    readout_part("C", fmtPrice(row.close), cls),
    readout_part("V", fmtVolume(row.volume)),
  ].join("");
}

function chart_tooltip(params) {
  const index = chart_index(params);
  chart_update_readout(index);
  return c.categories[index] || "";
}

function volume_data() {
  return c.ohlcv.map((row) => ({
    value: row.volume,
    itemStyle: { color: row.close >= row.open ? chartSettings.volume.upColor : chartSettings.volume.downColor }
  }));
}

function chart_add_candles(series) {
  series.push({
    name: payload.config.symbol,
    type: "candlestick",
    data: c.candles,
    xAxisIndex: 0,
    yAxisIndex: 0,
    itemStyle: {
      color: chartSettings.candles.upColor,
      color0: chartSettings.candles.downColor,
      borderColor: chartSettings.candles.upBorderColor,
      borderColor0: chartSettings.candles.downBorderColor
    },
    z: 5
  });
}

function chart_add_volume(series) {
  series.push({
    name: "Volume",
    type: "bar",
    xAxisIndex: 1,
    yAxisIndex: 1,
    data: volume_data(),
    barWidth: "60%",
    silent: true,
    z: 1
  });
}

function chart_overlay_style(name, kind) {
  const styles = chartSettings.overlays || {};
  const style = styles[name] || styles.default || {};
  const color = style.color || "#94a3b8";
  return {
    color,
    width: kind === "box" ? (style.boxWidth ?? 1.2) : (style.lineWidth ?? 0.8),
    opacity: kind === "box" ? (style.boxOpacity ?? 0.75) : (style.lineOpacity ?? 0.35),
    dash: styles.dash || "dashed",
  };
}

function chart_line_style(item) {
  const indicators = chartSettings.indicators || {};
  const indicatorStyles = {
    ema9: indicators.ema9Color || "#f59e0b",
    ema21: indicators.ema21Color || "#06b6d4",
    ema200: indicators.ema200Color || "#a855f7",
  };
  if (indicatorStyles[item.style_name]) {
    return { color: indicatorStyles[item.style_name], width: 1.4, dash: "solid", opacity: 1 };
  }
  return chart_overlay_style(item.style_name || "default", "line");
}

function chart_marker_style(item) {
  const styles = {
    bull_cross: { color: chartSettings.signals.bullColor, symbol: "circle", size: 7, rotate: 0 },
    bear_cross: { color: chartSettings.signals.bearColor, symbol: "circle", size: 7, rotate: 0 },
    bull_signal: { color: chartSettings.signals.bullColor, symbol: "triangle", size: 13, rotate: 0 },
    bear_signal: { color: chartSettings.signals.bearColor, symbol: "triangle", size: 13, rotate: 180 },
    entry: { color: chartSettings.fills.entryColor, symbol: "circle", size: 9, rotate: 0 },
    exit_profit: { color: chartSettings.fills.exitProfitColor, symbol: "circle", size: 19, rotate: 0 },
    exit_loss: { color: chartSettings.fills.exitLossColor, symbol: "circle", size: 19, rotate: 0 },
  };
  return styles[item.style_name] || { color: "#94a3b8", symbol: "circle", size: 11, rotate: 0 };
}

function chart_add_dashed_line(series, name, data, style, closeShape = false) {
  const points = closeShape && data.length ? data.concat([data[0]]) : data;
  series.push({
    name,
    type: "line",
    data: points,
    xAxisIndex: 0,
    yAxisIndex: 0,
    showSymbol: false,
    silent: true,
    lineStyle: { color: style.color, width: style.width, type: style.dash, opacity: style.opacity },
    z: 6
  });
}

function equity_values(overStart) {
  const start = payload.config.starting_balance;
  const values = bot.equity.equity;
  return values.map((value, index) => {
    const current = overStart ? value >= start : value < start;
    const previous = index > 0 ? (overStart ? values[index - 1] >= start : values[index - 1] < start) : false;
    const next = index + 1 < values.length ? (overStart ? values[index + 1] >= start : values[index + 1] < start) : false;
    return current || previous || next ? value : null;
  });
}

function chart_add_equity(series) {
  series.push({
    name: "Equity Above",
    type: "line",
    data: equity_values(true),
    xAxisIndex: 2,
    yAxisIndex: 2,
    showSymbol: false,
    smooth: false,
    step: chartSettings.equity.step,
    lineStyle: { width: 1.8, color: chartSettings.equity.aboveColor },
    itemStyle: { color: chartSettings.equity.aboveColor },
    markLine: {
      silent: true,
      symbol: "none",
      label: { show: false },
      lineStyle: { color: chartSettings.equity.baselineColor, width: 1 },
      data: [{ yAxis: payload.config.starting_balance }]
    },
    z: 4
  });
  series.push({
    name: "Equity Below",
    type: "line",
    data: equity_values(false),
    xAxisIndex: 2,
    yAxisIndex: 2,
    showSymbol: false,
    smooth: false,
    step: chartSettings.equity.step,
    lineStyle: { width: 1.8, color: chartSettings.equity.belowColor },
    itemStyle: { color: chartSettings.equity.belowColor },
    z: 4
  });
}

function chart_add_lines(series, lines) {
  lines.forEach((line) => {
    series.push({
      name: line.name,
      type: "line",
      data: line.data,
      xAxisIndex: 0,
      yAxisIndex: 0,
      showSymbol: false,
      smooth: true,
      connectNulls: false,
      lineStyle: { width: 1.4, color: line.color },
      itemStyle: { color: line.color },
      z: 7
    });
  });
}

function chart_add_markers(series, name, markers, color, symbol = "circle", size = 15, rotate = 0) {
  series.push({
    name,
    type: "scatter",
    data: markers,
    symbol,
    symbolSize: marker_size(symbol, size),
    symbolRotate: rotate,
    xAxisIndex: 0,
    yAxisIndex: 0,
    itemStyle: symbol === "circle"
      ? { color: "rgba(0,0,0,0)", borderColor: color, borderWidth: 2.4 }
      : { color },
    z: 10
  });
}

function marker_size(symbol, size) {
  if (symbol === "diamond") return 13;
  if (symbol === "triangle") return 13;
  return size;
}

function markers_by_kind(markers, kind) {
  return markers.filter((marker) => marker.kind === kind);
}

function chart_add_item(series, item) {
  if (item.kind === "line") {
    const style = chart_line_style(item);
    if (style.dash && style.dash !== "solid") {
      chart_add_dashed_line(series, item.name, item.data, style);
    } else {
      chart_add_lines(series, [{ name: item.name, data: item.data, color: style.color, smooth: item.smooth }]);
    }
  } else if (item.kind === "marker") {
    const style = chart_marker_style(item);
    chart_add_markers(series, item.name, item.data, style.color, style.symbol, style.size, style.rotate || 0);
  } else if (item.kind === "box") {
    chart_add_dashed_line(series, item.name, item.points, chart_overlay_style(item.style_name || "default", "box"), true);
  }
}

function chart_add_items(series, items) {
  (items || []).forEach((item) => chart_add_item(series, item));
}

function chart_create() {
  const chart = echarts.init(document.getElementById("chart"), undefined, { renderer: "canvas" });
  const series = [];
  chart_add_candles(series);
  chart_add_volume(series);
  chart_add_items(series, chartItems);
  chart_add_equity(series);

  chart.setOption({
  backgroundColor: "transparent",
  animation: false,
  tooltip: { trigger: "axis", axisPointer: { type: "cross" }, confine: true, formatter: chart_tooltip },
  legend: { show: false },
  axisPointer: { link: [{ xAxisIndex: "all" }], label: { backgroundColor: "#374151" } },
  graphic: [
    { type: "text", left: 12, top: 566, style: { text: "Volume", fill: "#7d8594", font: "12px Segoe UI" } },
    { type: "text", left: 12, top: 714, style: { text: "Equity", fill: "#7d8594", font: "12px Segoe UI" } }
  ],
  grid: [
    { left: 54, right: 86, top: 20, height: 500 },
    { left: 54, right: 86, top: 566, height: 116 },
    { left: 54, right: 86, top: 714, height: 120 }
  ],
  xAxis: [
    { type: "category", data: c.categories, axisLabel: { show: false }, axisTick: { show: false } },
    { type: "category", gridIndex: 1, data: c.categories, axisLabel: { show: false }, axisTick: { show: false } },
    { type: "category", gridIndex: 2, data: c.categories, axisLabel: { color: "#9ca3af", interval: "auto", formatter: chart_axis_time }, axisTick: { show: false } }
  ],
  yAxis: [
    { scale: true, position: "right", axisLabel: { color: "#9ca3af" }, splitLine: { show: false } },
    { gridIndex: 1, scale: true, position: "right", axisLabel: { color: "#9ca3af", formatter: fmtVolume }, splitLine: { show: false } },
    { gridIndex: 2, scale: true, position: "right", axisLabel: { color: "#9ca3af", formatter: fmtPrice }, splitLine: { show: false } }
  ],
  dataZoom: [
    { type: "inside", xAxisIndex: [0, 1, 2] },
    { type: "slider", xAxisIndex: [0, 1, 2], height: 22, bottom: 16 }
  ],
  series
  });
  chart_update_readout(c.ohlcv.length - 1);
  chart.on("updateAxisPointer", (event) => {
    const info = event.axesInfo && event.axesInfo[0];
    if (info && info.value != null) chart_update_readout(chart_index({ dataIndex: info.value }));
  });
  window.addEventListener("resize", () => chart.resize());
  return chart;
}

chart_create();
document.querySelectorAll(".tab-button").forEach((button) => {
  button.addEventListener("click", () => {
    const tab = button.dataset.tab;
    document.querySelectorAll(".tab-button").forEach((item) => item.classList.toggle("active", item === button));
    document.querySelectorAll(".tab-pane").forEach((pane) => pane.classList.toggle("active", pane.dataset.tabPanel === tab));
  });
});
</script>
</body>
</html>"""
    return (
        html.replace("__CHART_JSON__", chart_json)
        .replace("__BOT_NAME__", bot_name)
        .replace("__BOT_TITLE__", bot_title)
        .replace("__REPORT_LINKS__", report_links_html(payload, bot_name))
        .replace("__SUMMARY_CARDS__", summary_cards_html(payload, bot_name))
        .replace("__CHART_LEGEND__", chart_legend_html(payload, bot_name))
        .replace("__INITIAL_READOUT__", initial_readout_html(payload))
        .replace("__REPORT_TABS__", report_tabs_html(payload, bot_name))
    )


def write_sqlite(path: Path, bots: dict[str, dict[str, Any]], stats: dict[str, Any], timings: dict[str, float]) -> None:
    if path.exists():
        path.unlink()
    conn = sqlite3.connect(path)
    try:
        conn.execute("create table stats (bot text primary key, json text not null)")
        conn.execute("create table positions (bot text, position_id text, json text not null)")
        conn.execute("create table orders (bot text, client_order_id text, position_id text, json text not null)")
        conn.execute("create table fills (bot text, trade_id text, client_order_id text, position_id text, json text not null)")
        conn.execute("create table events (bot text, kind text, ts_event integer, json text not null)")
        conn.execute("create table timing (name text primary key, seconds real not null)")
        for bot, row in stats.items():
            conn.execute("insert into stats values (?, ?)", (bot, json.dumps(row)))
        for bot, output in bots.items():
            for row in output["positions"]:
                conn.execute("insert into positions values (?, ?, ?)", (bot, row["position_id"], json.dumps(row)))
            for row in output["orders"]:
                conn.execute("insert into orders values (?, ?, ?, ?)", (bot, row["client_order_id"], row["position_id"], json.dumps(row)))
            for row in output["fills"]:
                conn.execute("insert into fills values (?, ?, ?, ?, ?)", (bot, row["trade_id"], row["client_order_id"], row["position_id"], json.dumps(row)))
            for row in output.get("events", []):
                conn.execute("insert into events values (?, ?, ?, ?)", (bot, row.get("kind", ""), int(row.get("ts_event") or 0), json.dumps(row)))
        for name, seconds in timings.items():
            conn.execute("insert into timing values (?, ?)", (name, seconds))
        conn.commit()
    finally:
        conn.close()


def update_timing_outputs(run_dir: Path, timings: dict[str, float]) -> None:
    result_path = run_dir / "result.json"
    payload = json.loads(result_path.read_text(encoding="utf-8"))
    payload["timing_seconds"] = timings
    result_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    write_report_files(run_dir, payload)
    conn = sqlite3.connect(run_dir / "result.sqlite3")
    try:
        conn.execute("delete from timing")
        for name, seconds in timings.items():
            conn.execute("insert into timing values (?, ?)", (name, seconds))
        conn.commit()
    finally:
        conn.close()


def parse_date_us(value: str) -> int:
    return int(datetime.fromisoformat(value).replace(tzinfo=timezone.utc).timestamp() * 1_000_000)


def chart_time(ts_ms: int) -> str:
    return datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M")


def chart_time_us(ts_us: int) -> str:
    return chart_time(ts_us // 1000)


def bucket_index(timestamps_us: list[int], ts_us: int) -> int:
    if not timestamps_us:
        return 0
    return max(0, min(bisect_right(timestamps_us, ts_us) - 1, len(timestamps_us) - 1))


def nearest_index(timestamps: list[int], ts_ms: int) -> int:
    if not timestamps:
        return 0
    return min(range(len(timestamps)), key=lambda index: abs(timestamps[index] - ts_ms))


def role_from_client_order_id(value: str) -> str:
    if "entry" in value:
        return "entry"
    if "exit" in value:
        return "exit"
    if "upper_bound" in value:
        return "upper_bound"
    if "lower_bound" in value:
        return "lower_bound"
    if "run_end" in value:
        return "run_end"
    if "tp" in value:
        return "tp"
    if "sl" in value:
        return "sl"
    return "fill"


def money_value(value: Any) -> float:
    text = str(value).replace("_", "")
    try:
        return float(text.split()[0])
    except (IndexError, ValueError):
        return 0.0


def round_or_none(value: Any) -> float | None:
    if value is None:
        return None
    return round(float(value), 8)


if __name__ == "__main__":
    main()
