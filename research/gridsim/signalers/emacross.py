from __future__ import annotations

from typing import Any

import polars as pl
from nuubot.signalers.emacross.emacross import build_emacross_rows as standard_emacross_rows
from nuubot.signalers.emacross.emacross import check as standard_emacross_check

from ..chart_items import bucket_index, chart_time, line_item, marker_item
from ..config import BotConfig, ENTER_LONG, ENTER_SHORT, Event, child_section, require_int, require_section, require_text
from ..data import load_kline_candles


KIND = "emacross"
HOUR_MS = 3_600_000
HOUR_US = HOUR_MS * 1000
SIGNAL_LIST = {ENTER_LONG, ENTER_SHORT}
CAPABILITIES = {
    "signal_list": SIGNAL_LIST,
    "fields": {"atr", "action", "payload"},
    "payload_paths": {"regime", "atr", "atr_pct", "ema_fast", "ema_slow", "ema_regime", "regimes.trend.state"},
}


def validate_params(raw: dict[str, Any]) -> None:
    signaler = require_section(raw, "signaler")
    if require_text(signaler, "signal_kind") != KIND:
        raise RuntimeError("emacross signaler received non-emacross config")
    params = child_section(signaler, "signaler", KIND)
    ema_fast = require_int(params, "ema_fast")
    ema_slow = require_int(params, "ema_slow")
    ema_regime = require_int(params, "ema_regime")
    if ema_fast <= 0 or ema_slow <= 0 or ema_fast >= ema_slow:
        raise RuntimeError("emacross requires 0 < ema_fast < ema_slow")
    if ema_regime <= 0:
        raise RuntimeError("emacross requires ema_regime > 0")
    from ..data import timeframe_to_us

    timeframe_to_us(require_text(params, "interval_signal"))
    timeframe_to_us(require_text(params, "interval_regime"))


def load_data(config: BotConfig) -> tuple[pl.DataFrame, pl.DataFrame]:
    validate_params(config.raw)
    if config.data is not None:
        return (
            load_kline_candles(config.symbol, config.start, config.end, config.data, config.signaler.interval_signal),
            load_kline_candles(
                config.symbol,
                config.start,
                config.end,
                config.data,
                config.signaler.interval_regime,
            ),
        )
    candles = event_candles(config.events, HOUR_MS)
    return candles, candles


def calc_data(config: BotConfig, data: tuple[pl.DataFrame, pl.DataFrame]) -> tuple[dict[str, Any], ...]:
    candles, regime_candles = data
    return standard_emacross_rows(
        candles,
        regime_candles,
        ema_fast=config.signaler.ema_fast,
        ema_slow=config.signaler.ema_slow,
        ema_regime=config.signaler.ema_regime,
    )


def validate_calc(rows: tuple[dict[str, Any], ...]) -> None:
    if not rows:
        raise RuntimeError("emacross produced no rows")


def signals(rows: tuple[dict[str, Any], ...]) -> tuple[Event, ...]:
    output: list[Event] = []
    for row in rows:
        signal = standard_emacross_check(row)
        if signal is None:
            continue
        signal_ts = int(signal["signal_ts_us"]) // 1000
        output.append(
            Event(
                "signal",
                signal_ts,
                bid=float(row["close"]),
                ask=float(row["close"]),
                side=str(signal["side"]),
                signal_id=str(signal["signal_id"]),
                crossover_bar_ts=int(row["open_time_us"]) // 1000,
                signal_bar_ts=signal_ts,
                atr=float(signal.get("atr_regime") or 0.0),
                action=ENTER_LONG if str(signal["side"]) == "long" else ENTER_SHORT,
                payload=signal_payload(row, signal),
            )
        )
    return tuple(output)


def signal_payload(row: dict[str, Any], signal: dict[str, Any]) -> dict[str, Any]:
    close = float(row.get("close") or 0.0)
    ema_regime = row.get("ema_regime")
    atr = float(signal.get("atr_regime") or 0.0)
    return {
        "action": ENTER_LONG if str(signal["side"]) == "long" else ENTER_SHORT,
        "regime": "bull" if ema_regime is not None and close > float(ema_regime) else "bear" if ema_regime is not None and close < float(ema_regime) else "unknown",
        "atr": atr,
        "atr_pct": atr / close * 100 if close else None,
        "ema_fast": row.get("ema_fast"),
        "ema_slow": row.get("ema_slow"),
        "ema_regime": ema_regime,
        "regimes": {
            "trend": {
                "kind": "ema_regime",
                "state": "bull" if ema_regime is not None and close > float(ema_regime) else "bear" if ema_regime is not None and close < float(ema_regime) else "unknown",
                "ema_regime": ema_regime,
            },
            "volatility": {
                "kind": "atr_pct",
                "atr": atr,
                "atr_pct": atr / close * 100 if close else None,
            },
        },
        "confirmation_count": 2,
        "confirmations": ["ema_cross", "regime_filter"],
        "tags": ["emacross", str(signal["side"])],
    }


def event_candles(events: tuple[Event, ...], bucket_ms: int) -> pl.DataFrame:
    buckets: dict[int, dict[str, float | int]] = {}
    for event in sorted((row for row in events if row.kind == "quote"), key=lambda row: row.ts):
        bucket = event.ts // bucket_ms * bucket_ms
        mid = (event.bid + event.ask) / 2
        row = buckets.get(bucket)
        if row is None:
            buckets[bucket] = {
                "open_time_us": bucket * 1000,
                "close_time_us": (bucket + bucket_ms) * 1000 - 1,
                "event_ts_us": (bucket + bucket_ms) * 1000,
                "open": mid,
                "high": max(event.bid, event.ask, mid),
                "low": min(event.bid, event.ask, mid),
                "close": mid,
                "volume": 0.0,
            }
        else:
            row["high"] = max(float(row["high"]), event.bid, event.ask, mid)
            row["low"] = min(float(row["low"]), event.bid, event.ask, mid)
            row["close"] = mid
    return pl.DataFrame(list(buckets.values()))


def chart_display(rows: tuple[dict[str, Any], ...], quote_ts: list[int], ema_fast: int, ema_slow: int) -> list[dict[str, Any]]:
    if not rows:
        return []
    return [
        line_item(f"EMA {ema_fast}", ema_line(rows, "ema_fast", quote_ts), style_name="ema_fast"),
        line_item(f"EMA {ema_slow}", ema_line(rows, "ema_slow", quote_ts), style_name="ema_slow"),
        marker_item("Bull Cross", cross_markers(rows, quote_ts), "bull_cross", "bull_cross"),
        marker_item("Bear Cross", cross_markers(rows, quote_ts), "bear_cross", "bear_cross"),
    ]


def ema_line(rows: tuple[dict[str, Any], ...], key: str, quote_ts: list[int]) -> list[list[float | None]]:
    output: list[list[float | None]] = []
    for row in rows:
        value = row.get(key)
        output.append([bucket_index(quote_ts, int(row["open_time_us"]) // 1000), round(float(value), 8) if value is not None else None])
    return output


def cross_markers(rows: tuple[dict[str, Any], ...], quote_ts: list[int]) -> list[dict[str, Any]]:
    markers = []
    for row in rows:
        cross = str(row.get("cross") or "")
        if cross not in {"long", "short"} or row.get("ema_fast") is None or row.get("ema_slow") is None:
            continue
        open_ts = int(row["open_time_us"]) // 1000
        markers.append(
            {
                "name": "bull cross" if cross == "long" else "bear cross",
                "kind": "bull_cross" if cross == "long" else "bear_cross",
                "value": [bucket_index(quote_ts, open_ts), round((float(row["ema_fast"]) + float(row["ema_slow"])) / 2, 8)],
                "time": chart_time(open_ts),
                "event_time": chart_time(int(row["event_ts_us"]) // 1000),
            }
        )
    return markers
