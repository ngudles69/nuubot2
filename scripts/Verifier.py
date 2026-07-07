from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter
from typing import Any

import polars as pl
from nautilus_trader.persistence.catalog import ParquetDataCatalog

from nuubot.executors.trade.trade import TradeExecutor, TradeExecutorConfig, TradePlan
from nuubot.signalers.emacross.emacross import build_emacross_rows, check as check_emacross


DATA_ROOT = Path(r"C:\workspace\data\parquet")
QUOTE_ROOT = Path(r"C:\workspace\data\nautilus\quotes")
STARTING_BALANCE = 10_000.0


@dataclass
class ActiveTrade:
    plan: TradePlan
    quantity: float
    entry_ts_ns: int


def main() -> None:
    args = parse_args()
    data = load_signal_rows(args)
    results = [run_feed(args, data, tf) for tf in args.quotes]
    output: dict[str, Any] = {"results": results, "diffs_vs_1s": diffs(results, args.starting_balance)}
    if args.trades:
        output["trades"] = {tf: result.pop("_trades") for tf, result in zip(args.quotes, results)}
    else:
        for result in results:
            result.pop("_trades", None)
    print(json.dumps(output, indent=2))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Compare quote-feed granularity for EMA/TradeBot.")
    parser.add_argument("--symbol", default="BTCUSDT")
    parser.add_argument("--start", default="2025-01-01")
    parser.add_argument("--end", default="2025-04-01")
    parser.add_argument("--data-root", type=Path, default=DATA_ROOT)
    parser.add_argument("--quote-root", type=Path, default=QUOTE_ROOT)
    parser.add_argument("--quotes", nargs="+", default=["1s", "10s", "1m"])
    parser.add_argument("--starting-balance", type=float, default=STARTING_BALANCE)
    parser.add_argument("--trades", action="store_true")
    return parser.parse_args()


def load_signal_rows(args: argparse.Namespace) -> tuple[dict[int, dict[str, Any]], list[int]]:
    hourly = load_candles(args, "1h")
    four_hour = load_candles(args, "4h")
    rows = build_emacross_rows(hourly, four_hour)
    rows_by_ts_ns = {int(row["ts_ns"]): row for row in rows}
    return rows_by_ts_ns, sorted(rows_by_ts_ns)


def run_feed(args: argparse.Namespace, data: tuple[dict[int, dict[str, Any]], list[int]], tf: str) -> dict[str, Any]:
    rows_by_ts_ns, row_times = data
    start_ns = date_us(args.start) * 1000
    end_ns = date_us(args.end) * 1000
    load_start = perf_counter()
    ticks = ParquetDataCatalog(str((args.quote_root / args.symbol / tf).resolve())).quote_ticks(start=start_ns, end=end_ns)
    load_seconds = perf_counter() - load_start

    run_start = perf_counter()
    executor = TradeExecutor(TradeExecutorConfig())
    cash = args.starting_balance
    active: ActiveTrade | None = None
    pending_signal: dict[str, Any] | None = None
    used_signal_ids: set[str] = set()
    trades: list[dict[str, Any]] = []
    row_index = 0
    quote_count = 0
    signal_count = 0
    action_count = 0

    for tick in ticks:
        ts_ns = int(tick.ts_event)
        while row_index < len(row_times) and row_times[row_index] <= ts_ns:
            row = rows_by_ts_ns[row_times[row_index]]
            signal = check_emacross(row)
            if signal is not None:
                pending_signal = signal
                signal_count += 1
            row_index += 1

        quote_count += 1
        bid = float(tick.bid_price)
        ask = float(tick.ask_price)

        if pending_signal is not None and str(pending_signal["signal_id"]) not in used_signal_ids:
            signal_id = str(pending_signal["signal_id"])
            if int(pending_signal["signal_ts_us"]) * 1000 < ts_ns:
                if active is None:
                    entry_price = ask if pending_signal["side"] == "long" else bid
                    plan = executor.entry_plan(pending_signal, entry_price, cash)
                    if plan is not None:
                        active = ActiveTrade(plan=plan, quantity=plan.notional / plan.entry_price, entry_ts_ns=ts_ns)
                        used_signal_ids.add(signal_id)
                        action_count += 1
                else:
                    used_signal_ids.add(signal_id)
            pending_signal = None

        if active is None:
            continue

        exit_price = 0.0
        reason = ""
        if active.plan.side == "long":
            if bid >= active.plan.tp_price:
                exit_price = bid
                reason = "tp"
            elif bid <= active.plan.sl_price:
                exit_price = bid
                reason = "sl"
        else:
            if ask <= active.plan.tp_price:
                exit_price = ask
                reason = "tp"
            elif ask >= active.plan.sl_price:
                exit_price = ask
                reason = "sl"

        if reason:
            pnl = trade_pnl(active, exit_price)
            cash += pnl
            trades.append(
                {
                    "side": active.plan.side,
                    "entry_ts_ns": active.entry_ts_ns,
                    "exit_ts_ns": ts_ns,
                    "entry_price": active.plan.entry_price,
                    "exit_price": exit_price,
                    "pnl": pnl,
                    "reason": reason,
                    "signal_id": active.plan.signal_id,
                }
            )
            active = None

    run_seconds = perf_counter() - run_start
    stats = stats_row(tf, trades, quote_count, signal_count, action_count, load_seconds, run_seconds)
    stats["first_trades"] = trades[:3]
    stats["_trades"] = trades
    return stats


def trade_pnl(active: ActiveTrade, exit_price: float) -> float:
    if active.plan.side == "long":
        return (exit_price - active.plan.entry_price) * active.quantity
    return (active.plan.entry_price - exit_price) * active.quantity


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
    output = []
    for row in results:
        if row is baseline:
            continue
        output.append(
            {
                "quotes": row["quotes"],
                "net_pnl_diff": round(row["net_pnl"] - baseline["net_pnl"], 8),
                "net_pnl_diff_pct_of_start": round((row["net_pnl"] - baseline["net_pnl"]) / starting_balance * 100, 8),
                "avg_abs_pnl_diff": round(row["avg_abs_pnl"] - baseline["avg_abs_pnl"], 8),
                "bot_count_diff": row["bots"] - baseline["bots"],
                "win_rate_diff": round(row["win_rate"] - baseline["win_rate"], 8),
                "runtime_speedup_vs_1s": round(baseline["run_seconds"] / row["run_seconds"], 2) if row["run_seconds"] else None,
            }
        )
    return output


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
    start_month = start[:7]
    end_month = end[:7]
    files = sorted(path for path in folder.glob("*.parquet") if start_month <= path.stem[-7:] <= end_month)
    if not files:
        raise SystemExit(f"no source files in {folder}")
    return files


def date_us(value: str) -> int:
    return int(pl.Series([value]).str.to_datetime("%Y-%m-%d").dt.timestamp("us").item())


if __name__ == "__main__":
    main()

