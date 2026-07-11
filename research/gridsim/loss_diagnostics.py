from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from datetime import UTC, datetime
import json
import math
from pathlib import Path
import sqlite3
from statistics import mean
from typing import Any


DEFAULT_SWEEPRUN_ROOT = Path("workspace/research/gridsim/sweepruns")


@dataclass(frozen=True, slots=True)
class Trade:
    run_id: str
    year: str
    position_id: str
    side: str
    opened_at: int
    closed_at: int
    pnl: float
    exit_reason: str
    entry_price: float
    exit_price: float


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="tradebot-loss-diagnostics")
    parser.add_argument("runs", nargs="+", help="Sweeprun ids such as sr_6_18")
    parser.add_argument("--sweeprun-root", type=Path, default=DEFAULT_SWEEPRUN_ROOT)
    parser.add_argument("--output-dir", type=Path, default=Path("workspace/research/gridsim/diagnostics"))
    parser.add_argument("--window", type=int, default=10, help="Candles before/after crossover to emit")
    parser.add_argument("--hurst-lookback", type=int, default=48, help="Candles ending at crossover used for Hurst")
    args = parser.parse_args(argv)

    args.output_dir.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, Any]] = []
    window_rows: list[dict[str, Any]] = []
    for run_id in args.runs:
        run_dir = args.sweeprun_root / run_id
        rows_for_run, windows_for_run = analyze_run(run_dir, args.window, args.hurst_lookback)
        rows.extend(rows_for_run)
        window_rows.extend(windows_for_run)

    csv_path = args.output_dir / "tradebot_loss_diagnostics.csv"
    jsonl_path = args.output_dir / "tradebot_loss_windows.jsonl"
    write_csv(csv_path, rows)
    with jsonl_path.open("w", encoding="utf-8") as fh:
        for row in window_rows:
            fh.write(json.dumps(row, separators=(",", ":")) + "\n")

    summary = summarize(rows)
    summary_path = args.output_dir / "tradebot_loss_diagnostics_summary.json"
    summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps({"rows": len(rows), "csv": str(csv_path), "windows": str(jsonl_path), "summary": summary}, indent=2))


def analyze_run(run_dir: Path, window: int, hurst_lookback: int) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    run_id = run_dir.name
    payload = json.loads((run_dir / f"{run_id}.json").read_text(encoding="utf-8"))
    year = str(payload["config"]["general"]["start"][:4])
    signaler_rows = list(payload["signaler_rows"])
    signal_index = {str(row.get("signal_id")): idx for idx, row in enumerate(signaler_rows) if row.get("signal_id")}
    starts = [event for event in payload["events"] if event.get("kind") == "executor_start"]
    start_by_cycle = {cycle_no(str(event.get("signal_id", "")), starts, event): event for event in starts}
    trades = losing_trades(run_dir / f"{run_id}.db", run_id, year)

    rows: list[dict[str, Any]] = []
    windows: list[dict[str, Any]] = []
    for trade in trades:
        cycle = cycle_no(trade.position_id)
        start = start_by_cycle.get(cycle)
        if start is None:
            continue
        signal_id = str(start["signal_id"])
        idx = signal_index.get(signal_id)
        if idx is None:
            continue
        one_r = float(start["one_r"])
        entry = float(start["entry"])
        stop = float(start["stop_price"])
        target = float(start["target_price"]) if start.get("target_price") is not None else None
        window_start = max(0, idx - window)
        before_after = signaler_rows[window_start : min(len(signaler_rows), idx + window + 1)]
        trade_rows = rows_between(signaler_rows, trade.opened_at, trade.closed_at)
        post_stop_rows = rows_after(signaler_rows, trade.closed_at, window)
        pre_hurst_rows = signaler_rows[max(0, idx - hurst_lookback + 1) : idx + 1]
        features = classify_loss(
            side=trade.side,
            one_r=one_r,
            entry=entry,
            signal_idx=idx,
            signaler_rows=signaler_rows,
            trade_rows=trade_rows,
            post_stop_rows=post_stop_rows,
            pre_hurst_rows=pre_hurst_rows,
            window=window,
        )
        diagnostic = {
            "run_id": run_id,
            "year": year,
            "position_id": trade.position_id,
            "side": trade.side,
            "opened_at": trade.opened_at,
            "opened_at_utc": iso_ms(trade.opened_at),
            "closed_at": trade.closed_at,
            "closed_at_utc": iso_ms(trade.closed_at),
            "duration_hours": round((trade.closed_at - trade.opened_at) / 3_600_000, 4),
            "signal_id": signal_id,
            "crossover_at": int(start["crossover_bar_ts"]),
            "crossover_at_utc": iso_ms(int(start["crossover_bar_ts"])),
            "signal_bar_at": int(start["signal_bar_ts"]),
            "signal_bar_at_utc": iso_ms(int(start["signal_bar_ts"])),
            "entry_price": entry,
            "stop_price": stop,
            "target_price": target,
            "signal_atr": number_value(start.get("atr")),
            "atr_multiple": number_value(start.get("atr_multiple")),
            "one_r": one_r,
            "exit_reason": trade.exit_reason,
            "pnl": round(trade.pnl, 8),
            **features,
        }
        rows.append(diagnostic)
        windows.append(
            {
                "run_id": run_id,
                "position_id": trade.position_id,
                "classification": diagnostic["classification"],
                "crossover_at_utc": diagnostic["crossover_at_utc"],
                "candles_1h": [window_candle(row, window_start + offset - idx) for offset, row in enumerate(before_after)],
            }
        )
    return rows, windows


def losing_trades(db_path: Path, run_id: str, year: str) -> list[Trade]:
    with sqlite3.connect(db_path) as con:
        con.row_factory = sqlite3.Row
        rows = con.execute(
            """
            select
              p.position_id,
              p.side,
              p.opened_at,
              p.closed_at,
              p.realized_pnl,
              exit_order.role as exit_reason,
              entry_fill.price as entry_price,
              exit_fill.price as exit_price
            from positions p
            join orders entry_order
              on entry_order.position_id = p.position_id
             and entry_order.role = 'entry'
            join fills entry_fill
              on entry_fill.order_id = entry_order.order_id
            join orders exit_order
              on exit_order.position_id = p.position_id
             and exit_order.role != 'entry'
            join fills exit_fill
              on exit_fill.order_id = exit_order.order_id
            where p.realized_pnl < 0
            order by p.opened_at
            """
        ).fetchall()
    return [
        Trade(
            run_id=run_id,
            year=year,
            position_id=str(row["position_id"]),
            side=str(row["side"]),
            opened_at=int(row["opened_at"]),
            closed_at=int(row["closed_at"]),
            pnl=float(row["realized_pnl"]),
            exit_reason=str(row["exit_reason"]),
            entry_price=float(row["entry_price"]),
            exit_price=float(row["exit_price"]),
        )
        for row in rows
    ]


def classify_loss(
    *,
    side: str,
    one_r: float,
    entry: float,
    signal_idx: int,
    signaler_rows: list[dict[str, Any]],
    trade_rows: list[dict[str, Any]],
    post_stop_rows: list[dict[str, Any]],
    pre_hurst_rows: list[dict[str, Any]],
    window: int,
) -> dict[str, Any]:
    post_rows = signaler_rows[signal_idx : min(len(signaler_rows), signal_idx + window + 1)]
    opposite = "short" if side == "long" else "long"
    opposite_cross_idx = next((i for i, row in enumerate(post_rows) if row.get("cross") == opposite), None)
    opposite_signal_idx = next((i for i, row in enumerate(post_rows) if row.get("signal") == opposite), None)
    opposite_before_stop = any(row.get("cross") == opposite or row.get("signal") == opposite for row in trade_rows)
    mfe_r, mae_r = excursion_r(side, entry, one_r, trade_rows)
    post_stop_recovery_r, post_stop_worse_r = excursion_r(side, entry, one_r, post_stop_rows)
    signal_row = signaler_rows[signal_idx]
    post3 = signaler_rows[min(len(signaler_rows) - 1, signal_idx + 3)]
    post10 = signaler_rows[min(len(signaler_rows) - 1, signal_idx + window)]
    signed_post3_r = signed_move_r(side, float(signal_row["close"]), float(post3["close"]), one_r)
    signed_post10_r = signed_move_r(side, float(signal_row["close"]), float(post10["close"]), one_r)
    ema_diff_at_cross = float(signal_row["ema_diff"] or 0.0)
    ema_diff_post3 = float(post3["ema_diff"] or 0.0)
    ema_diff_post10 = float(post10["ema_diff"] or 0.0)
    pre_closes = [float(row["close"]) for row in pre_hurst_rows if row.get("close") is not None]
    hurst = hurst_rs(pre_closes)
    hurst_bucket = hurst_label(hurst)

    if opposite_cross_idx is not None or opposite_signal_idx is not None or opposite_before_stop:
        classification = "whipsaw_crossback"
        reason = "EMA crossed/signaled back against the trade within the diagnostic window or before stop."
    elif post_stop_recovery_r >= 1.0:
        classification = "stop_too_tight_recovered"
        reason = "Trade stopped, then price recovered at least 1R in the original direction within the post-stop window."
    elif mfe_r >= 1.0:
        classification = "gave_back_after_1r"
        reason = "Trade moved at least 1R in favor before later stopping out."
    elif hurst is not None and hurst < 0.45 and mfe_r < 0.5 and signed_post3_r < 0.25:
        classification = "low_momentum_chop"
        reason = "Pre-signal Hurst was mean-reverting/choppy and the trade never produced 0.5R follow-through."
    elif mfe_r < 0.5:
        classification = "no_followthrough"
        reason = "Signal had less than 0.5R favorable excursion before stop."
    else:
        classification = "reversal_after_partial_followthrough"
        reason = "Signal had some follow-through but reversed before target."

    return {
        "classification": classification,
        "classification_reason": reason,
        "hurst_pre48": round(hurst, 6) if hurst is not None else None,
        "hurst_bucket": hurst_bucket,
        "mfe_r_until_stop": round(mfe_r, 6),
        "mae_r_until_stop": round(mae_r, 6),
        "post_stop_recovery_r_10h": round(post_stop_recovery_r, 6),
        "post_stop_worse_r_10h": round(post_stop_worse_r, 6),
        "signed_close_move_r_3h": round(signed_post3_r, 6),
        "signed_close_move_r_10h": round(signed_post10_r, 6),
        "ema_diff_at_cross": round(ema_diff_at_cross, 8),
        "ema_diff_post3": round(ema_diff_post3, 8),
        "ema_diff_post10": round(ema_diff_post10, 8),
        "opposite_cross_within_10h": opposite_cross_idx is not None,
        "opposite_signal_within_10h": opposite_signal_idx is not None,
        "opposite_cross_before_stop": opposite_before_stop,
        "bars_to_opposite_cross": opposite_cross_idx,
        "bars_to_opposite_signal": opposite_signal_idx,
    }


def rows_between(rows: list[dict[str, Any]], start_ms: int, end_ms: int) -> list[dict[str, Any]]:
    start_us = start_ms * 1000
    end_us = end_ms * 1000
    return [row for row in rows if start_us <= int(row["event_ts_us"]) <= end_us]


def rows_after(rows: list[dict[str, Any]], start_ms: int, count: int) -> list[dict[str, Any]]:
    start_us = start_ms * 1000
    output = [row for row in rows if int(row["event_ts_us"]) > start_us]
    return output[:count]


def excursion_r(side: str, entry: float, one_r: float, rows: list[dict[str, Any]]) -> tuple[float, float]:
    if not rows or one_r <= 0:
        return 0.0, 0.0
    if side == "long":
        favorable = max(float(row["high"]) - entry for row in rows)
        adverse = entry - min(float(row["low"]) for row in rows)
    else:
        favorable = entry - min(float(row["low"]) for row in rows)
        adverse = max(float(row["high"]) for row in rows) - entry
    return favorable / one_r, adverse / one_r


def signed_move_r(side: str, start: float, end: float, one_r: float) -> float:
    if one_r <= 0:
        return 0.0
    return (end - start) / one_r if side == "long" else (start - end) / one_r


def number_value(value: Any) -> float | None:
    if isinstance(value, int | float):
        return float(value)
    return None


def hurst_rs(values: list[float]) -> float | None:
    if len(values) < 24:
        return None
    returns = [math.log(values[i] / values[i - 1]) for i in range(1, len(values)) if values[i - 1] > 0 and values[i] > 0]
    if len(returns) < 16:
        return None
    sizes = [size for size in (8, 12, 16, 24) if size <= len(returns)]
    points: list[tuple[float, float]] = []
    for size in sizes:
        rs_values = []
        for start in range(0, len(returns) - size + 1, size):
            chunk = returns[start : start + size]
            avg = mean(chunk)
            deviations = []
            total = 0.0
            for value in chunk:
                total += value - avg
                deviations.append(total)
            spread = max(deviations) - min(deviations)
            variance = sum((value - avg) ** 2 for value in chunk) / len(chunk)
            std = math.sqrt(variance)
            if std > 0:
                rs_values.append(spread / std)
        if rs_values:
            points.append((math.log(size), math.log(mean(rs_values))))
    if len(points) < 2:
        return None
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    x_bar = mean(xs)
    y_bar = mean(ys)
    denom = sum((x - x_bar) ** 2 for x in xs)
    if denom == 0:
        return None
    return sum((x - x_bar) * (y - y_bar) for x, y in zip(xs, ys, strict=True)) / denom


def hurst_label(value: float | None) -> str:
    if value is None:
        return "na"
    if value < 0.45:
        return "mean_reverting"
    if value > 0.55:
        return "persistent"
    return "neutral"


def cycle_no(position_id: str, starts: list[dict[str, Any]] | None = None, event: dict[str, Any] | None = None) -> int:
    if event is not None and starts is not None:
        return starts.index(event) * 2 + 1
    try:
        return int(position_id.rsplit(":cycle:", 1)[1])
    except (IndexError, ValueError):
        return -1


def window_candle(row: dict[str, Any], offset: int) -> dict[str, Any]:
    return {
        "offset_from_crossover": offset,
        "open_time_utc": iso_us(int(row["open_time_us"])),
        "close_time_utc": iso_us(int(row["close_time_us"])),
        "open": row.get("open"),
        "high": row.get("high"),
        "low": row.get("low"),
        "close": row.get("close"),
        "ema_fast": row.get("ema_fast"),
        "ema_slow": row.get("ema_slow"),
        "ema_diff": row.get("ema_diff"),
        "ema_regime": row.get("ema_regime"),
        "atr_regime": row.get("atr_regime"),
        "cross": row.get("cross"),
        "signal": row.get("signal"),
    }


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    fields = list(rows[0])
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    by_class: dict[str, dict[str, Any]] = {}
    for row in rows:
        item = by_class.setdefault(str(row["classification"]), {"trades": 0, "pnl": 0.0})
        item["trades"] += 1
        item["pnl"] += float(row["pnl"])
    for item in by_class.values():
        item["pnl"] = round(float(item["pnl"]), 8)
    return {"losses": len(rows), "by_classification": by_class}


def iso_ms(value: int) -> str:
    return datetime.fromtimestamp(value / 1000, UTC).isoformat()


def iso_us(value: int) -> str:
    return datetime.fromtimestamp(value / 1_000_000, UTC).isoformat()


if __name__ == "__main__":
    main()
