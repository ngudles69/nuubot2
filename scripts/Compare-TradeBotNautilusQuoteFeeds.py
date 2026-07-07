from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter
from typing import Any

import polars as pl
from nautilus_trader.backtest.engine import BacktestEngine
from nautilus_trader.config import BacktestEngineConfig, LoggingConfig, StrategyConfig
from nautilus_trader.model.data import Bar, BarSpecification, BarType
from nautilus_trader.model.enums import AccountType, AggregationSource, BarAggregation, OmsType, OrderSide, TimeInForce, PriceType
from nautilus_trader.model.identifiers import ClientOrderId, InstrumentId, PositionId, Venue
from nautilus_trader.model.objects import Money
from nautilus_trader.persistence.catalog import ParquetDataCatalog
from nautilus_trader.test_kit.providers import TestInstrumentProvider
from nautilus_trader.trading.strategy import Strategy

from nuubot.executors.trade.trade import TradeExecutor, TradeExecutorConfig, TradePlan
from nuubot.signalers.emacross.emacross import build_emacross_rows, check as check_emacross


DATA_ROOT = Path(r"C:\workspace\data\parquet")
QUOTE_ROOT = Path(r"C:\workspace\data\nautilus\quotes")
STARTING_BALANCE = 10_000.0


class QuoteTradeBotConfig(StrategyConfig, frozen=True):
    instrument_id: InstrumentId
    signal_bar_type: BarType
    rows: tuple[dict[str, Any], ...]
    starting_balance: float
    risk_pct: float


@dataclass
class BotState:
    position_id: PositionId
    plan: TradePlan
    quantity: float
    entry_px: float = 0.0
    entry_ts_ns: int = 0


class QuoteTradeBot(Strategy):
    trades: list[dict[str, Any]] = []
    signal_count = 0
    action_count = 0
    quote_count = 0

    def __init__(self, config: QuoteTradeBotConfig) -> None:
        super().__init__(config)
        self.rows = sorted(config.rows, key=lambda row: int(row["ts_ns"]))
        self.rows_by_ts = {int(row["ts_ns"]): row for row in self.rows}
        self.pending_signal: dict[str, Any] | None = None
        self.used_signal_ids: set[str] = set()
        self.executor = TradeExecutor(TradeExecutorConfig(risk_pct=config.risk_pct))
        self.cash = config.starting_balance
        self.active: BotState | None = None
        self.order_seq = 0

    def on_start(self) -> None:
        self.subscribe_bars(self.config.signal_bar_type)
        self.subscribe_quote_ticks(self.config.instrument_id)

    def on_bar(self, bar: Bar) -> None:
        row = self.rows_by_ts.get(int(bar.ts_event))
        if row is None:
            return
        signal = check_emacross(row)
        if signal is not None:
            self.pending_signal = signal
            type(self).signal_count += 1

    def on_quote_tick(self, tick) -> None:
        type(self).quote_count += 1
        ts_ns = int(tick.ts_event)

        if self.pending_signal is not None and str(self.pending_signal["signal_id"]) not in self.used_signal_ids:
            self.maybe_enter(ts_ns, float(tick.ask_price), float(tick.bid_price))
            self.pending_signal = None

        if self.active is not None:
            self.maybe_exit(float(tick.bid_price), float(tick.ask_price))

    def maybe_enter(self, ts_ns: int, ask: float, bid: float) -> None:
        if self.active is not None or self.pending_signal is None:
            return
        if int(self.pending_signal["signal_ts_us"]) * 1000 >= ts_ns:
            return
        signal_id = str(self.pending_signal["signal_id"])
        entry_price = ask if self.pending_signal["side"] == "long" else bid
        plan = self.executor.entry_plan(self.pending_signal, entry_price, self.cash)
        if plan is None:
            return
        instrument = self.cache.instrument(self.config.instrument_id)
        quantity = instrument.make_qty(plan.notional / plan.entry_price)
        if float(quantity) <= 0:
            return
        self.order_seq += 1
        position_id = PositionId(f"tradebot:{self.order_seq}")
        side = OrderSide.BUY if plan.side == "long" else OrderSide.SELL
        order = self.order_factory.market(
            instrument_id=self.config.instrument_id,
            order_side=side,
            quantity=quantity,
            time_in_force=TimeInForce.GTC,
            client_order_id=ClientOrderId(f"tradebot-{self.order_seq}-entry"),
            tags=["bot:tradebot", "role:entry", f"signal:{signal_id}", f"side:{plan.side}"],
        )
        self.active = BotState(position_id=position_id, plan=plan, quantity=float(quantity))
        self.used_signal_ids.add(signal_id)
        type(self).action_count += 1
        self.submit_order(order, position_id=position_id)

    def maybe_exit(self, bid: float, ask: float) -> None:
        if self.active is None:
            return
        reason = ""
        side = self.active.plan.side
        if side == "long":
            if bid >= self.active.plan.tp_price:
                reason = "tp"
            elif bid <= self.active.plan.sl_price:
                reason = "sl"
        elif side == "short":
            if ask <= self.active.plan.tp_price:
                reason = "tp"
            elif ask >= self.active.plan.sl_price:
                reason = "sl"
        if not reason:
            return
        self.order_seq += 1
        exit_side = OrderSide.SELL if side == "long" else OrderSide.BUY
        order = self.order_factory.market(
            instrument_id=self.config.instrument_id,
            order_side=exit_side,
            quantity=self.cache.instrument(self.config.instrument_id).make_qty(self.active.quantity),
            time_in_force=TimeInForce.GTC,
            reduce_only=True,
            client_order_id=ClientOrderId(f"tradebot-{self.order_seq}-{reason}"),
            tags=["bot:tradebot", f"role:{reason}", f"signal:{self.active.plan.signal_id}", f"side:{side}"],
        )
        self.submit_order(order, position_id=self.active.position_id)

    def on_order_filled(self, event) -> None:
        if self.active is None or event.position_id != self.active.position_id:
            return
        role = role_from_order_id(str(event.client_order_id))
        px = float(event.last_px)
        ts_ns = int(event.ts_event)
        if role == "entry":
            self.active.entry_px = px
            self.active.entry_ts_ns = ts_ns
            return
        pnl = (
            (px - self.active.entry_px) * self.active.quantity
            if self.active.plan.side == "long"
            else (self.active.entry_px - px) * self.active.quantity
        )
        self.cash += pnl
        type(self).trades.append(
            {
                "signal_id": self.active.plan.signal_id,
                "side": self.active.plan.side,
                "entry_ts_ns": self.active.entry_ts_ns,
                "exit_ts_ns": ts_ns,
                "entry_price": self.active.entry_px,
                "exit_price": px,
                "pnl": pnl,
                "reason": role,
            }
        )
        self.active = None


def main() -> None:
    args = parse_args()
    rows = load_signal_rows(args)
    results = [run_feed(args, rows, tf) for tf in args.quotes]
    print(json.dumps({"results": results, "diffs_vs_1s": diffs(results, args.starting_balance)}, indent=2))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Compare Nautilus-matched TradeBot quote feeds.")
    parser.add_argument("--symbol", default="BTCUSDT")
    parser.add_argument("--start", default="2025-01-01")
    parser.add_argument("--end", default="2025-04-01")
    parser.add_argument("--data-root", type=Path, default=DATA_ROOT)
    parser.add_argument("--quote-root", type=Path, default=QUOTE_ROOT)
    parser.add_argument("--quotes", nargs="+", default=["1s", "10s", "1m"])
    parser.add_argument("--starting-balance", type=float, default=STARTING_BALANCE)
    return parser.parse_args()


def run_feed(args: argparse.Namespace, rows: tuple[dict[str, Any], ...], tf: str) -> dict[str, Any]:
    instrument = TestInstrumentProvider.btcusdt_binance()
    bar_type = BarType(instrument.id, BarSpecification(1, BarAggregation.HOUR, PriceType.LAST), AggregationSource.EXTERNAL)
    start_ns = date_us(args.start) * 1000
    end_ns = date_us(args.end) * 1000
    load_start = perf_counter()
    bars = nautilus_bars(rows, instrument, bar_type)
    ticks = ParquetDataCatalog(str((args.quote_root / args.symbol / tf).resolve())).quote_ticks(start=start_ns, end=end_ns)
    load_seconds = perf_counter() - load_start

    QuoteTradeBot.trades = []
    QuoteTradeBot.signal_count = 0
    QuoteTradeBot.action_count = 0
    QuoteTradeBot.quote_count = 0
    engine = BacktestEngine(BacktestEngineConfig(logging=LoggingConfig(bypass_logging=True), run_analysis=False))
    engine.add_venue(Venue("BINANCE"), OmsType.HEDGING, AccountType.MARGIN, [Money.from_str(f"{args.starting_balance} USDT")], use_position_ids=True)
    engine.add_instrument(instrument)
    engine.add_data(bars)
    engine.add_data(ticks)
    engine.add_strategy(
        QuoteTradeBot(
            QuoteTradeBotConfig(
                instrument_id=instrument.id,
                signal_bar_type=bar_type,
                rows=rows,
                starting_balance=args.starting_balance,
                risk_pct=2.0,
                strategy_id=f"quote-tradebot-{tf}",
            )
        )
    )
    run_start = perf_counter()
    engine.run()
    run_seconds = perf_counter() - run_start
    engine.dispose()
    return stats_row(tf, QuoteTradeBot.trades, QuoteTradeBot.quote_count, QuoteTradeBot.signal_count, QuoteTradeBot.action_count, load_seconds, run_seconds)


def load_signal_rows(args: argparse.Namespace) -> tuple[dict[str, Any], ...]:
    return build_emacross_rows(load_candles(args, "1h"), load_candles(args, "4h"))


def nautilus_bars(rows: tuple[dict[str, Any], ...], instrument: Any, bar_type: BarType) -> list[Bar]:
    return [
        Bar(
            bar_type,
            instrument.make_price(row["open"]),
            instrument.make_price(row["high"]),
            instrument.make_price(row["low"]),
            instrument.make_price(row["close"]),
            instrument.make_qty(row["volume"]),
            int(row["ts_ns"]),
            int(row["ts_ns"]),
        )
        for row in rows
    ]


def stats_row(tf: str, trades: list[dict[str, Any]], quote_count: int, signal_count: int, action_count: int, load_seconds: float, run_seconds: float) -> dict[str, Any]:
    pnls = [float(row["pnl"]) for row in trades]
    abs_pnls = [abs(pnl) for pnl in pnls]
    wins = sum(1 for pnl in pnls if pnl >= 0)
    losses = sum(1 for pnl in pnls if pnl < 0)
    return {
        "quotes": tf,
        "quote_count": quote_count,
        "signal_count": signal_count,
        "actions": action_count,
        "bots": len(trades),
        "wins": wins,
        "losses": losses,
        "win_rate": round(wins / len(trades) * 100, 8) if trades else 0.0,
        "net_pnl": round(sum(pnls), 8),
        "avg_pnl": round(sum(pnls) / len(pnls), 8) if pnls else 0.0,
        "avg_abs_pnl": round(sum(abs_pnls) / len(abs_pnls), 8) if abs_pnls else 0.0,
        "load_seconds": round(load_seconds, 6),
        "run_seconds": round(run_seconds, 6),
    }


def diffs(results: list[dict[str, Any]], starting_balance: float) -> list[dict[str, Any]]:
    baseline = next((row for row in results if row["quotes"] == "1s"), None)
    if baseline is None:
        return []
    return [
        {
            "quotes": row["quotes"],
            "net_pnl_diff": round(row["net_pnl"] - baseline["net_pnl"], 8),
            "net_pnl_diff_pct_of_start": round((row["net_pnl"] - baseline["net_pnl"]) / starting_balance * 100, 8),
            "avg_abs_pnl_diff": round(row["avg_abs_pnl"] - baseline["avg_abs_pnl"], 8),
            "bot_count_diff": row["bots"] - baseline["bots"],
            "win_rate_diff": round(row["win_rate"] - baseline["win_rate"], 8),
            "runtime_speedup_vs_1s": round(baseline["run_seconds"] / row["run_seconds"], 2) if row["run_seconds"] else None,
        }
        for row in results
        if row is not baseline
    ]


def load_candles(args: argparse.Namespace, timeframe: str) -> pl.DataFrame:
    files = source_files(args.data_root / args.symbol / timeframe, args.start, args.end)
    start_us = date_us(args.start)
    end_us = date_us(args.end)
    return (
        pl.scan_parquet([str(path) for path in files])
        .select("open_time_us", "close_time_us", "open", "high", "low", "close", "volume")
        .filter((pl.col("open_time_us") >= start_us) & (pl.col("open_time_us") < end_us))
        .with_columns((pl.col("close_time_us") + 1).alias("event_ts_us"))
        .sort("open_time_us")
        .collect()
    )


def source_files(folder: Path, start: str, end: str) -> list[Path]:
    files = sorted(path for path in folder.glob("*.parquet") if start[:7] <= path.stem[-7:] <= end[:7])
    if not files:
        raise SystemExit(f"no source files in {folder}")
    return files


def date_us(value: str) -> int:
    return int(pl.Series([value]).str.to_datetime("%Y-%m-%d").dt.timestamp("us").item())


def role_from_order_id(value: str) -> str:
    if value.endswith("-entry"):
        return "entry"
    if value.endswith("-tp"):
        return "tp"
    if value.endswith("-sl"):
        return "sl"
    return "fill"


if __name__ == "__main__":
    main()

