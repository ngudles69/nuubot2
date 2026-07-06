from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from datetime import datetime, timezone
from html import escape
import json
from pathlib import Path
import sqlite3
from time import perf_counter
from typing import Any

import polars as pl
from nautilus_trader.backtest.engine import BacktestEngine
from nautilus_trader.config import BacktestEngineConfig, LoggingConfig, StrategyConfig
from nautilus_trader.model.data import Bar, BarSpecification, BarType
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
from nautilus_trader.test_kit.providers import TestInstrumentProvider
from nautilus_trader.trading.strategy import Strategy


DATA_ROOT = Path(r"C:\workspace\data\parquet")
RESULT_ROOT = Path("workspace/results")
STARTING_BALANCE_USDT = 10_000.0
GRID_COMMITTED_USDT = 5_000.0
GRID_USABLE_USDT = 4_750.0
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
    start: str
    end: str
    data_root: Path
    result_root: Path
    candle_style: str
    candle_color: str


class EmaStrategyConfig(StrategyConfig, frozen=True):
    bot_name: str
    bar_type: BarType
    instrument_id: InstrumentId
    rows: tuple[dict[str, Any], ...]
    starting_balance: float


class TradeBotStrategyConfig(EmaStrategyConfig, frozen=True):
    risk_pct: float


class GridBotStrategyConfig(EmaStrategyConfig, frozen=True):
    grid_levels: int
    grid_usable: float
    committed_capital: float


class TradeBotStrategy(Strategy):
    def __init__(self, config: TradeBotStrategyConfig) -> None:
        super().__init__(config)
        self.bar_type = config.bar_type
        self.instrument_id = config.instrument_id
        self.rows = {int(row["ts_ns"]): row for row in config.rows}
        self.risk_pct = config.risk_pct
        self.cash = config.starting_balance
        self.active_position_id: PositionId | None = None
        self.active_side = ""
        self.tp_price = 0.0
        self.sl_price = 0.0
        self.order_seq = 0

    def on_start(self) -> None:
        self.subscribe_bars(self.bar_type)

    def on_stop(self) -> None:
        pass

    def on_bar(self, bar: Bar) -> None:
        row = self.rows.get(int(bar.ts_event))
        if row is None:
            return

        # Exit active position.
        if self.active_position_id is not None:
            close_price = float(bar.close)
            if self.active_side == "long" and (float(bar.high) >= self.tp_price or float(bar.low) <= self.sl_price):
                self.close_active("tp" if float(bar.high) >= self.tp_price else "sl", close_price)
            elif self.active_side == "short" and (float(bar.low) <= self.tp_price or float(bar.high) >= self.sl_price):
                self.close_active("tp" if float(bar.low) <= self.tp_price else "sl", close_price)
            return

        # Enter on signal.
        signal = row["signal"]
        if signal not in {"long", "short"}:
            return
        if row["atr_4h"] is None:
            return
        atr = float(row["atr_4h"])
        if atr <= 0:
            return
        self.open_trade(signal, float(bar.close), atr, int(bar.ts_event))

    def on_order_filled(self, event) -> None:
        if event.position_id != self.active_position_id:
            return
        if event.order_side.name == "BUY":
            signed = float(event.last_qty)
        else:
            signed = -float(event.last_qty)
        self.cash -= signed * float(event.last_px)
        self.cash -= money_value(event.commission)

    def open_trade(self, side: str, price: float, atr: float, ts_ns: int) -> None:
        instrument = self.cache.instrument(self.instrument_id)
        notional = max(self.cash * self.risk_pct / 100, 10.0)
        quantity = instrument.make_qty(notional / price)
        if float(quantity) <= 0:
            return
        self.order_seq += 1
        position_id = PositionId(f"tradebot:{self.order_seq}")
        order = self.order_factory.market(
            instrument_id=self.instrument_id,
            order_side=OrderSide.BUY if side == "long" else OrderSide.SELL,
            quantity=quantity,
            time_in_force=TimeInForce.GTC,
            client_order_id=ClientOrderId(f"tradebot-{self.order_seq}-entry"),
            tags=["bot:tradebot", f"role:entry", f"side:{side}"],
        )
        self.submit_order(order, position_id=position_id)
        self.active_position_id = position_id
        self.active_side = side
        if side == "long":
            self.tp_price = price + atr
            self.sl_price = price - atr / 3
        else:
            self.tp_price = price - atr
            self.sl_price = price + atr / 3

    def close_active(self, reason: str, price: float) -> None:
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
        self.active_position_id = None
        self.active_side = ""
        self.tp_price = 0.0
        self.sl_price = 0.0


class GridBotStrategy(Strategy):
    def __init__(self, config: GridBotStrategyConfig) -> None:
        super().__init__(config)
        self.bar_type = config.bar_type
        self.instrument_id = config.instrument_id
        self.rows = {int(row["ts_ns"]): row for row in config.rows}
        self.grid_levels = config.grid_levels
        self.grid_usable = config.grid_usable
        self.committed_capital = config.committed_capital
        self.active = False
        self.upper = 0.0
        self.lower = 0.0
        self.levels: list[float] = []
        self.level_positions: dict[int, PositionId] = {}
        self.order_seq = 0
        self.completed = False

    def on_start(self) -> None:
        self.subscribe_bars(self.bar_type)

    def on_stop(self) -> None:
        pass

    def on_bar(self, bar: Bar) -> None:
        row = self.rows.get(int(bar.ts_event))
        if row is None or self.completed:
            return

        # Exit whole grid.
        if self.active and (float(bar.high) >= self.upper or float(bar.low) <= self.lower):
            self.exit_grid("upper_bound" if float(bar.high) >= self.upper else "lower_bound")
            self.completed = True
            return

        # Start one grid.
        if row["atr_4h"] is None:
            return
        if not self.active and row["signal"] == "long" and float(row["atr_4h"]) > 0:
            self.start_grid(float(bar.close), float(row["atr_4h"]))

    def on_order_filled(self, event) -> None:
        tags = self.order_tags(event.client_order_id)
        if tags.get("bot") != "gridbot" or tags.get("role") != "entry":
            return
        level = int(tags["level"])
        if level + 1 >= len(self.levels):
            return
        self.place_grid_exit(level, self.levels[level + 1], event.position_id)

    def start_grid(self, entry_price: float, atr: float) -> None:
        self.active = True
        self.upper = entry_price + atr * 1.5
        self.lower = entry_price - atr * 1.5
        step = (self.upper - self.lower) / (self.grid_levels - 1)
        self.levels = [self.lower + step * index for index in range(self.grid_levels)]
        current_level = min(range(len(self.levels)), key=lambda index: abs(self.levels[index] - entry_price))
        per_level_usdt = self.grid_usable / (self.grid_levels - 2)

        # Seed sells above entry with one entry order per level.
        for level in range(current_level, self.grid_levels - 1):
            self.place_grid_entry(level, entry_price, per_level_usdt, seeded=True)

        # Place buy grid below entry.
        for level in range(1, current_level):
            self.place_grid_entry(level, self.levels[level], per_level_usdt, seeded=False)

    def place_grid_entry(self, level: int, price: float, notional: float, seeded: bool) -> None:
        instrument = self.cache.instrument(self.instrument_id)
        quantity = instrument.make_qty(notional / price)
        if float(quantity) <= 0:
            return
        self.order_seq += 1
        position_id = PositionId(f"gridbot:level:{level}:cycle:{self.order_seq}")
        self.level_positions[level] = position_id
        if seeded:
            order = self.order_factory.market(
                instrument_id=self.instrument_id,
                order_side=OrderSide.BUY,
                quantity=quantity,
                time_in_force=TimeInForce.GTC,
                client_order_id=ClientOrderId(f"gridbot-{self.order_seq}-L{level}-entry"),
                tags=["bot:gridbot", "role:entry", f"level:{level}", "seeded:true"],
            )
        else:
            order = self.order_factory.limit(
                instrument_id=self.instrument_id,
                order_side=OrderSide.BUY,
                quantity=quantity,
                price=instrument.make_price(price),
                time_in_force=TimeInForce.GTC,
                client_order_id=ClientOrderId(f"gridbot-{self.order_seq}-L{level}-entry"),
                tags=["bot:gridbot", "role:entry", f"level:{level}", "seeded:false"],
            )
        self.submit_order(order, position_id=position_id)

    def place_grid_exit(self, level: int, price: float, position_id: PositionId) -> None:
        instrument = self.cache.instrument(self.instrument_id)
        position = self.cache.position(position_id)
        if position is None or not position.is_open:
            return
        self.order_seq += 1
        order = self.order_factory.limit(
            instrument_id=self.instrument_id,
            order_side=OrderSide.SELL,
            quantity=instrument.make_qty(float(position.quantity)),
            price=instrument.make_price(price),
            time_in_force=TimeInForce.GTC,
            reduce_only=True,
            client_order_id=ClientOrderId(f"gridbot-{self.order_seq}-L{level}-exit"),
            tags=["bot:gridbot", "role:grid_exit", f"level:{level}"],
        )
        self.submit_order(order, position_id=position_id)

    def exit_grid(self, reason: str) -> None:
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
    timer = Timer()
    config = RunConfig(
        symbol=args.symbol,
        start=args.start,
        end=args.end,
        data_root=Path(args.data_root),
        result_root=Path(args.result_root),
        candle_style=args.candle_style,
        candle_color=args.candle_color,
    )

    with timer.time("total"):
        with timer.time("load_data"):
            data = load_market_data(config)
        with timer.time("prepare_nautilus"):
            instrument = TestInstrumentProvider.btcusdt_perp_binance()
            bar_type = BarType(
                instrument.id,
                BarSpecification(1, BarAggregation.HOUR, PriceType.LAST),
                AggregationSource.EXTERNAL,
            )
            bars = nautilus_bars(data.hourly, instrument, bar_type)
        trade = run_bot("tradebot", TradeBotStrategy, trade_config(bar_type, instrument.id, data.signal_rows), bars, instrument, timer)
        grid = run_bot("gridbot", GridBotStrategy, grid_config(bar_type, instrument.id, data.signal_rows), bars, instrument, timer)
        with timer.time("write_outputs"):
            run_dir = write_outputs(config, data, {"tradebot": trade, "gridbot": grid}, timer.values)

    timer.values["total"] = round(timer.values["total"], 6)
    update_timing_outputs(run_dir, timer.values)
    print(json.dumps({"run_dir": str(run_dir), "timing_seconds": timer.values}, indent=2))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--symbol", default="BTCUSDT")
    parser.add_argument("--start", default="2025-01-01")
    parser.add_argument("--end", default="2025-03-31")
    parser.add_argument("--data-root", default=str(DATA_ROOT))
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
    files = parquet_files(config.data_root, config.symbol, config.start, config.end)
    start_us = parse_date_us(config.start)
    end_us = parse_date_us(config.end)
    frame = (
        pl.scan_parquet([str(path) for path in files])
        .select("open_time_us", "open", "high", "low", "close", "volume")
        .filter((pl.col("open_time_us") >= start_us) & (pl.col("open_time_us") < end_us))
    )
    hourly = aggregate_bars(frame, 3_600_000_000).collect()
    four_hour = aggregate_bars(frame, 14_400_000_000).collect()
    if hourly.is_empty() or four_hour.is_empty():
        raise RuntimeError("no bars loaded from parquet")
    return MarketData(hourly=hourly, four_hour=four_hour, signal_rows=signals(hourly, four_hour))


def parquet_files(data_root: Path, symbol: str, start: str, end: str) -> list[Path]:
    folder = data_root / symbol / "1s"
    if not folder.exists():
        raise FileNotFoundError(f"missing parquet folder: {folder}")
    start_month = start[:7]
    end_month = end[:7]
    files = sorted(path for path in folder.glob("*.parquet") if start_month <= path.stem[-7:] <= end_month)
    if not files:
        raise FileNotFoundError(f"no parquet files for {symbol} between {start} and {end}")
    return files


def aggregate_bars(frame: pl.LazyFrame, interval_us: int) -> pl.LazyFrame:
    return (
        frame.with_columns(((pl.col("open_time_us") // interval_us) * interval_us + interval_us).alias("ts_us"))
        .group_by("ts_us")
        .agg(
            pl.col("open").first().alias("open"),
            pl.col("high").max().alias("high"),
            pl.col("low").min().alias("low"),
            pl.col("close").last().alias("close"),
            pl.col("volume").sum().alias("volume"),
        )
        .sort("ts_us")
    )


def signals(hourly: pl.DataFrame, four_hour: pl.DataFrame) -> tuple[dict[str, Any], ...]:
    four = four_hour.with_columns(
        pl.col("close").ewm_mean(span=200, adjust=False).alias("ema_200_4h"),
        true_range(four_hour).rolling_mean(10).alias("atr_4h"),
    ).select("ts_us", "ema_200_4h", "atr_4h")
    rows = hourly.with_columns(
        pl.col("close").ewm_mean(span=9, adjust=False).alias("ema_9"),
        pl.col("close").ewm_mean(span=21, adjust=False).alias("ema_21"),
    )
    rows = rows.with_columns((pl.col("ema_9") - pl.col("ema_21")).alias("ema_diff"))
    rows = rows.with_columns(pl.col("ema_diff").shift(1).alias("prev_ema_diff"))
    rows = rows.join_asof(four, on="ts_us", strategy="backward")
    rows = rows.with_columns(
        pl.when((pl.col("prev_ema_diff") <= 0) & (pl.col("ema_diff") > 0) & (pl.col("close") > pl.col("ema_200_4h")))
        .then(pl.lit("long"))
        .when((pl.col("prev_ema_diff") >= 0) & (pl.col("ema_diff") < 0) & (pl.col("close") < pl.col("ema_200_4h")))
        .then(pl.lit("short"))
        .otherwise(pl.lit(""))
        .alias("signal"),
        (pl.col("ts_us") * 1000).alias("ts_ns"),
    )
    return tuple(rows.to_dicts())


def true_range(frame: pl.DataFrame) -> pl.Series:
    prev_close = frame["close"].shift(1)
    high_low = frame["high"] - frame["low"]
    high_prev = (frame["high"] - prev_close).abs()
    low_prev = (frame["low"] - prev_close).abs()
    return pl.max_horizontal(high_low, high_prev, low_prev).fill_null(high_low)


def nautilus_bars(frame: pl.DataFrame, instrument: Any, bar_type: BarType) -> list[Bar]:
    bars = []
    for row in frame.iter_rows(named=True):
        ts_ns = int(row["ts_us"]) * 1000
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


def trade_config(bar_type: BarType, instrument_id: InstrumentId, rows: tuple[dict[str, Any], ...]) -> TradeBotStrategyConfig:
    return TradeBotStrategyConfig(
        bot_name="tradebot",
        bar_type=bar_type,
        instrument_id=instrument_id,
        rows=rows,
        starting_balance=STARTING_BALANCE_USDT,
        risk_pct=2.0,
        strategy_id="tradebot-001",
    )


def grid_config(bar_type: BarType, instrument_id: InstrumentId, rows: tuple[dict[str, Any], ...]) -> GridBotStrategyConfig:
    return GridBotStrategyConfig(
        bot_name="gridbot",
        bar_type=bar_type,
        instrument_id=instrument_id,
        rows=rows,
        starting_balance=STARTING_BALANCE_USDT,
        grid_levels=11,
        grid_usable=GRID_USABLE_USDT,
        committed_capital=GRID_COMMITTED_USDT,
        strategy_id="gridbot-001",
    )


def run_bot(
    name: str,
    strategy_cls: type[Strategy],
    strategy_config: EmaStrategyConfig,
    bars: list[Bar],
    instrument: Any,
    timer: Timer,
) -> dict[str, Any]:
    with timer.time(f"backtest_{name}"):
        engine = BacktestEngine(BacktestEngineConfig(logging=LoggingConfig(bypass_logging=True), run_analysis=True))
        engine.add_venue(
            Venue("BINANCE"),
            OmsType.HEDGING,
            AccountType.MARGIN,
            [Money.from_str("10000 USDT")],
            bar_execution=True,
            trade_execution=False,
            use_position_ids=True,
        )
        engine.add_instrument(instrument)
        engine.add_data(bars)
        engine.add_strategy(strategy_cls(strategy_config))
        engine.run()
        output = export_bot(name, engine)
        engine.dispose()
        return output


def export_bot(name: str, engine: BacktestEngine) -> dict[str, Any]:
    orders = [order_row(name, order) for order in engine.cache.orders()]
    positions = [position_row(name, position) for position in engine.cache.positions()]
    fills = []
    for position in engine.cache.positions():
        for event in position.events:
            if event.__class__.__name__ == "OrderFilled":
                fills.append(fill_row(name, event))
    stats = stats_row(name, positions, orders, fills)
    return {"stats": stats, "positions": positions, "orders": orders, "fills": fills}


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
        "avg_px": float(order.avg_px) if order.avg_px else 0.0,
        "tags_json": json.dumps(list(order.tags or [])),
        "ts_init": int(order.ts_init),
    }


def position_row(bot: str, position: Any) -> dict[str, Any]:
    return {
        "bot": bot,
        "position_id": str(position.id),
        "strategy_id": str(position.strategy_id),
        "instrument_id": str(position.instrument_id),
        "status": "closed" if position.is_closed else "open",
        "side": position.side.name.lower(),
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


def stats_row(bot: str, positions: list[dict[str, Any]], orders: list[dict[str, Any]], fills: list[dict[str, Any]]) -> dict[str, Any]:
    closed = [position for position in positions if position["status"] == "closed"]
    pnl = sum(position["total_pnl"] for position in closed)
    if bot == "tradebot":
        bots = len(closed)
        wins = sum(1 for position in closed if position["total_pnl"] >= 0)
        losses = sum(1 for position in closed if position["total_pnl"] < 0)
    else:
        bots = 1 if positions or orders or fills else 0
        wins = 1 if bots and pnl >= 0 else 0
        losses = 1 if bots and pnl < 0 else 0
    denominator = STARTING_BALANCE_USDT
    return {
        "bot": bot,
        "starting_balance": STARTING_BALANCE_USDT,
        "net_pnl": round(pnl, 8),
        "net_pnl_pct": round(pnl / denominator * 100, 8),
        "bots": bots,
        "positions": len(positions),
        "closed_positions": len(closed),
        "orders": len(orders),
        "fills": len(fills),
        "wins": wins,
        "losses": losses,
        "win_rate": round(wins / bots * 100, 8) if bots else 0.0,
    }


def write_outputs(config: RunConfig, data: MarketData, bots: dict[str, dict[str, Any]], timings: dict[str, float]) -> Path:
    run_dir = config.result_root / f"{config.symbol.lower()}_{config.start}_{config.end}".replace(":", "")
    run_dir.mkdir(parents=True, exist_ok=True)
    payload = result_payload(config, data, bots, timings)
    (run_dir / "result.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    write_report_files(run_dir, payload)
    write_sqlite(run_dir / "result.sqlite3", bots, payload["stats"], timings)
    return run_dir


def write_report_files(run_dir: Path, payload: dict[str, Any]) -> None:
    (run_dir / "report_gridbot.html").write_text(report_html(payload, "gridbot"), encoding="utf-8")
    (run_dir / "report_tradebot.html").write_text(report_html(payload, "tradebot"), encoding="utf-8")
    (run_dir / "report.html").write_text(report_html(payload, "gridbot"), encoding="utf-8")


def result_payload(config: RunConfig, data: MarketData, bots: dict[str, dict[str, Any]], timings: dict[str, float]) -> dict[str, Any]:
    hourly = data.hourly.to_dicts()
    signals_by_ts = {int(row["ts_us"]): row for row in data.signal_rows}
    settings = chart_settings(config.candle_style, config.candle_color)
    return {
        "config": {
            "symbol": config.symbol,
            "start": config.start,
            "end": config.end,
            "data_root": str(config.data_root),
            "starting_balance": STARTING_BALANCE_USDT,
            "tradebot_risk_pct": 2.0,
            "grid_levels": 11,
            "grid_usable": GRID_USABLE_USDT,
            "grid_committed": GRID_COMMITTED_USDT,
            "hedge_note": "5000 USDT reserved but not traded in this proof.",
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
                    "ts_us": row["ts_us"],
                }
                for row in hourly
            ],
            "candles": [[row["open"], row["close"], row["low"], row["high"]] for row in hourly],
            "indicators": indicator_display(hourly, signals_by_ts, settings),
            "signals": signal_markers(hourly, signals_by_ts),
            "bots": {name: bot_display(bot, hourly) for name, bot in bots.items()},
        },
        "bots": bots,
    }


def chart_categories(hourly: list[dict[str, Any]]) -> list[str]:
    categories = [chart_time(int(row["ts_us"]) // 1000) for row in hourly]
    last_us = int(hourly[-1]["ts_us"])
    categories.extend(chart_time((last_us + CHART_BAR_US * index) // 1000) for index in range(1, CHART_RIGHT_PAD_BARS + 1))
    return categories


def indicator_display(hourly: list[dict[str, Any]], signals_by_ts: dict[int, dict[str, Any]], settings: dict[str, Any]) -> list[dict[str, Any]]:
    colors = settings["indicators"]
    return [
        {"name": "EMA 9", "color": colors["ema9Color"], "data": [round_or_none(signals_by_ts[int(row["ts_us"])]["ema_9"]) for row in hourly]},
        {"name": "EMA 21", "color": colors["ema21Color"], "data": [round_or_none(signals_by_ts[int(row["ts_us"])]["ema_21"]) for row in hourly]},
        {"name": "EMA 200 4h", "color": colors["ema200Color"], "data": [round_or_none(signals_by_ts[int(row["ts_us"])]["ema_200_4h"]) for row in hourly]},
    ]


def signal_markers(hourly: list[dict[str, Any]], signals_by_ts: dict[int, dict[str, Any]]) -> list[dict[str, Any]]:
    markers = []
    for index, row in enumerate(hourly):
        signal = signals_by_ts[int(row["ts_us"])]["signal"]
        if signal not in {"long", "short"}:
            continue
        price = row["low"] * 0.995 if signal == "long" else row["high"] * 1.005
        markers.append(
            {
                "name": "bull signal" if signal == "long" else "bear signal",
                "kind": "bull" if signal == "long" else "bear",
                "value": [index, round(price, 2)],
                "reason": f"ema_cross_{signal}",
                "time": chart_time(int(row["ts_us"]) // 1000),
            }
        )
    return markers


def bot_display(bot: dict[str, Any], hourly: list[dict[str, Any]]) -> dict[str, Any]:
    timestamps = [int(row["ts_us"]) // 1000 for row in hourly]
    return {
        "positions": bot["positions"],
        "orders": bot["orders"],
        "fills": bot["fills"],
        "markers": order_markers(bot["fills"], timestamps),
        "equity": equity_curve(bot, hourly),
    }


def order_markers(fills: list[dict[str, Any]], timestamps: list[int]) -> list[dict[str, Any]]:
    markers = []
    pnl_by_position = fill_pnl_by_position(fills)
    for fill in fills:
        ts_ms = fill["ts_event"] // 1_000_000
        index = nearest_index(timestamps, ts_ms)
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
        ts_ns = int(row["ts_us"]) * 1000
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


def report_links_html(bot_name: str) -> str:
    links = [("gridbot", "GridBot"), ("tradebot", "TradeBot")]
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


def summary_row(label: str, value: str, tone: str = "") -> str:
    return f'<div class="summary-row"><span class="summary-label">{label}</span><span class="summary-value {tone}">{value}</span></div>'


def summary_card(title: str, rows: list[tuple[str, str, str]]) -> str:
    body = "".join(summary_row(label, value, tone) for label, value, tone in rows)
    return f'<div class="summary-card"><div class="summary-title">{title}</div>{body}</div>'


def summary_cards_html(payload: dict[str, Any], bot_name: str) -> str:
    stats = payload["stats"][bot_name]
    timing = payload.get("timing_seconds", {})
    bots = max(int(stats.get("bots", stats["closed_positions"])), 0)
    orders = max(int(stats["orders"]), 0)
    fills = max(int(stats["fills"]), 0)
    avg_pnl = stats["net_pnl"] / bots if bots else 0.0
    fills_per_order = fills / orders if orders else 0.0
    pnl_tone = metric_tone(float(stats["net_pnl"]))
    return '<div class="summary-grid">' + "".join(
        [
            summary_card(
                "Info",
                [
                    ("Bot", bot_name, ""),
                    ("Symbol", payload["config"]["symbol"], ""),
                    ("Window", f'{payload["config"]["start"]} -> {payload["config"]["end"]}', ""),
                    ("Candles", f'{len(payload["chart"]["ohlcv"]):,}', ""),
                ],
            ),
            summary_card(
                "Performance",
                [
                    ("Bots", f'{stats.get("bots", stats["closed_positions"]):,}', ""),
                    ("Positions", f'{stats["positions"]:,}', ""),
                    ("Orders", f'{orders:,}', ""),
                    ("Fills", f'{fills:,}', ""),
                ],
            ),
            summary_card(
                "Ratios",
                [
                    ("Win Rate", f'{stats["win_rate"]:.2f}%', metric_tone(float(stats["win_rate"]) - 50)),
                    ("Avg PnL", f'{avg_pnl:,.2f}', metric_tone(avg_pnl)),
                    ("Fills / Order", f'{fills_per_order:.2f}', ""),
                    ("Runtime", f'{float(timing.get("total", 0.0)):.3f}s', ""),
                ],
            ),
            summary_card(
                "PnL / Win Rate",
                [
                    ("Net PnL", f'{stats["net_pnl"]:,.2f}', pnl_tone),
                    ("PnL %", f'{stats["net_pnl_pct"]:.4f}%', pnl_tone),
                    ("Win Rate", f'{stats["win_rate"]:.2f}%', metric_tone(float(stats["win_rate"]) - 50)),
                    ("Start", f'{payload["config"]["starting_balance"]:,.2f}', ""),
                ],
            ),
            summary_card("Wins", [("Wins", f'{stats["wins"]:,}', "positive"), ("Winning %", f'{stats["win_rate"]:.2f}%', "positive")]),
            summary_card("Losses", [("Losses", f'{stats["losses"]:,}', "negative"), ("Losing %", f'{100 - stats["win_rate"]:.2f}%', "negative")]),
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
        ("Bull Signal", settings["signals"]["bullColor"], "diamond"),
        ("Bear Signal", settings["signals"]["bearColor"], "diamond"),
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
    when = chart_time(int(row["ts_us"]) // 1000)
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
  const text = String(value || "");
  const parts = text.split(" ");
  if (parts.length !== 2) return text;
  const previous = index > 0 ? String(c.categories[index - 1] || "").split(" ")[0] : "";
  const day = parts[0];
  if (index === 0 || previous !== day || parts[1] === "00:00" || parts[1] === "01:00") return day.slice(5);
  return parts[1];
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

function chart_add_markers(series, name, markers, color, symbol = "circle") {
  series.push({
    name,
    type: "scatter",
    data: markers,
    symbol,
    symbolSize: symbol === "diamond" ? 13 : 15,
    xAxisIndex: 0,
    yAxisIndex: 0,
    itemStyle: symbol === "circle"
      ? { color: "rgba(0,0,0,0)", borderColor: color, borderWidth: 2.4 }
      : { color },
    z: 10
  });
}

function markers_by_kind(markers, kind) {
  return markers.filter((marker) => marker.kind === kind);
}

function chart_create() {
  const chart = echarts.init(document.getElementById("chart"), undefined, { renderer: "canvas" });
  const series = [];
  chart_add_candles(series);
  chart_add_volume(series);
  chart_add_lines(series, c.indicators);
  chart_add_markers(series, "Bull Signal", markers_by_kind(c.signals, "bull"), chartSettings.signals.bullColor, "diamond");
  chart_add_markers(series, "Bear Signal", markers_by_kind(c.signals, "bear"), chartSettings.signals.bearColor, "diamond");
  chart_add_markers(series, "Entry", markers_by_kind(bot.markers, "entry"), chartSettings.fills.entryColor);
  chart_add_markers(series, "Exit Profit", markers_by_kind(bot.markers, "exit_profit"), chartSettings.fills.exitProfitColor);
  chart_add_markers(series, "Exit Loss", markers_by_kind(bot.markers, "exit_loss"), chartSettings.fills.exitLossColor);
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
    { type: "category", gridIndex: 2, data: c.categories, axisLabel: { color: "#9ca3af", formatter: chart_axis_time }, axisTick: { show: false } }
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
        .replace("__REPORT_LINKS__", report_links_html(bot_name))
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
