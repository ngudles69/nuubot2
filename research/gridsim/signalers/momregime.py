from __future__ import annotations

from math import isfinite
from typing import Any

import polars as pl

from nuubot.signalers.emacross.emacross import true_range

from ..chart_items import bucket_index, chart_time, line_item, marker_item
from ..config import BotConfig, ENTER_LONG, ENTER_SHORT, Event, REGIME_CHANGE, child_section, require_int, require_section, require_text
from ..data import load_kline_candles, timeframe_to_us
from .emacross import event_candles


KIND = "momregime"
SIGNAL_LIST = {ENTER_LONG, ENTER_SHORT, REGIME_CHANGE}
CAPABILITIES = {
    "signal_list": SIGNAL_LIST,
    "fields": {"atr", "action", "payload"},
    "payload_paths": {
        "regime",
        "previous_regime",
        "atr_pct",
        "momentum_pct",
        "regimes.trend.state",
        "regimes.volatility.atr_pct",
        "momentum.state",
        "confirmation_count",
        "confirmations",
        "hurst_value",
    },
}


def validate_params(raw: dict[str, Any]) -> None:
    signaler = require_section(raw, "signaler")
    if require_text(signaler, "signal_kind") != KIND:
        raise RuntimeError("momregime signaler received non-momregime config")
    params = child_section(signaler, "signaler", KIND)
    ema_fast = require_int(params, "ema_fast")
    ema_slow = require_int(params, "ema_slow")
    ema_regime = require_int(params, "ema_regime")
    if ema_fast <= 0 or ema_slow <= 0 or ema_fast >= ema_slow:
        raise RuntimeError("momregime requires 0 < ema_fast < ema_slow")
    if ema_regime <= 0:
        raise RuntimeError("momregime requires ema_regime > 0")
    timeframe_to_us(require_text(params, "interval_signal"))
    timeframe_to_us(require_text(params, "interval_regime"))
    if int(params.get("momentum_lookback", 1)) <= 0:
        raise RuntimeError("momregime requires momentum_lookback > 0")
    if int(params.get("atr_period", 10)) <= 0:
        raise RuntimeError("momregime requires atr_period > 0")


def params(config: BotConfig) -> dict[str, Any]:
    return child_section(require_section(config.raw, "signaler"), "signaler", KIND)


def load_data(config: BotConfig) -> tuple[pl.DataFrame, pl.DataFrame]:
    validate_params(config.raw)
    row = params(config)
    interval_signal = str(row.get("interval_signal") or "1h")
    interval_regime = str(row.get("interval_regime") or "4h")
    if config.data is not None:
        return (
            load_kline_candles(config.symbol, config.start, config.end, config.data, interval_signal),
            load_kline_candles(config.symbol, config.start, config.end, config.data, interval_regime),
        )
    return (
        event_candles(config.events, timeframe_to_us(interval_signal) // 1000),
        event_candles(config.events, timeframe_to_us(interval_regime) // 1000),
    )


def calc_data(config: BotConfig, data: tuple[pl.DataFrame, pl.DataFrame]) -> tuple[dict[str, Any], ...]:
    candles, regime_candles = data
    row = params(config)
    ema_fast = int(row.get("ema_fast") or 9)
    ema_slow = int(row.get("ema_slow") or 21)
    ema_regime = int(row.get("ema_regime") or 200)
    atr_period = int(row.get("atr_period") or 10)
    momentum_lookback = int(row.get("momentum_lookback") or 1)
    min_momentum_pct = float(row.get("min_momentum_pct") or 0.0)
    min_atr_pct = float(row.get("min_atr_pct") or 0.0)
    emit_regime_changes = bool(row.get("emit_regime_changes", True))

    candles = candles.sort("event_ts_us")
    regime_candles = regime_candles.sort("event_ts_us")
    regime = regime_candles.with_columns(
        pl.col("close").ewm_mean(span=ema_regime, adjust=False).alias("ema_regime"),
        true_range(regime_candles).rolling_mean(atr_period).alias("atr_regime"),
    ).select("event_ts_us", "ema_regime", "atr_regime").set_sorted("event_ts_us")
    rows = candles.with_columns(
        pl.col("close").ewm_mean(span=ema_fast, adjust=False).alias("ema_fast"),
        pl.col("close").ewm_mean(span=ema_slow, adjust=False).alias("ema_slow"),
        true_range(candles).rolling_mean(atr_period).alias("atr_signal"),
        ((pl.col("close") / pl.col("close").shift(momentum_lookback) - 1.0) * 100.0).alias("momentum_pct"),
    ).set_sorted("event_ts_us")
    rows = rows.join_asof(regime, on="event_ts_us", strategy="backward")
    rows = rows.with_columns(
        (pl.col("atr_regime") / pl.col("close") * 100.0).alias("atr_pct"),
        pl.when(pl.col("close") > pl.col("ema_regime"))
        .then(pl.lit("bull"))
        .when(pl.col("close") < pl.col("ema_regime"))
        .then(pl.lit("bear"))
        .otherwise(pl.lit("neutral"))
        .alias("regime"),
    )
    rows = rows.with_columns(
        pl.col("regime").shift(1).fill_null("").alias("previous_regime"),
        pl.when((pl.col("ema_fast") > pl.col("ema_slow")) & (pl.col("momentum_pct") >= min_momentum_pct) & (pl.col("regime") == "bull") & (pl.col("atr_pct") >= min_atr_pct))
        .then(pl.lit("long"))
        .when((pl.col("ema_fast") < pl.col("ema_slow")) & (pl.col("momentum_pct") <= -min_momentum_pct) & (pl.col("regime") == "bear") & (pl.col("atr_pct") >= min_atr_pct))
        .then(pl.lit("short"))
        .otherwise(pl.lit(""))
        .alias("raw_signal"),
    )
    rows = rows.with_columns(
        pl.col("raw_signal").shift(1).fill_null("").alias("previous_raw_signal"),
        ((pl.col("regime") != pl.col("previous_regime")) & (pl.col("previous_regime") != "") & pl.lit(emit_regime_changes)).alias("regime_changed"),
    )
    rows = rows.with_columns(
        pl.when((pl.col("raw_signal") != "") & (pl.col("raw_signal") != pl.col("previous_raw_signal")))
        .then(pl.col("raw_signal"))
        .otherwise(pl.lit(""))
        .alias("signal")
    )
    rows = rows.with_columns(
        pl.when(pl.col("signal") != "")
        .then(pl.concat_str(pl.lit("momregime:"), pl.col("event_ts_us").cast(pl.Utf8), pl.lit(":entry:"), pl.col("signal")))
        .otherwise(pl.lit(""))
        .alias("signal_id"),
        pl.when(pl.col("regime_changed"))
        .then(pl.concat_str(pl.lit("momregime:"), pl.col("event_ts_us").cast(pl.Utf8), pl.lit(":regime:"), pl.col("regime")))
        .otherwise(pl.lit(""))
        .alias("regime_signal_id"),
        pl.when(pl.col("signal") != "").then(pl.lit(3)).otherwise(pl.lit(0)).alias("confirmation_count"),
    )
    return tuple(rows.to_dicts())


def validate_calc(rows: tuple[dict[str, Any], ...]) -> None:
    if not rows:
        raise RuntimeError("momregime produced no rows")


def signals(rows: tuple[dict[str, Any], ...]) -> tuple[Event, ...]:
    output: list[Event] = []
    for row in rows:
        signal_ts = int(row["event_ts_us"]) // 1000
        if row.get("regime_changed") and row.get("regime_signal_id"):
            output.append(
                Event(
                    "signal",
                    signal_ts,
                    bid=float(row["close"]),
                    ask=float(row["close"]),
                    side="",
                    signal_id=str(row["regime_signal_id"]),
                    crossover_bar_ts=int(row["open_time_us"]) // 1000,
                    signal_bar_ts=signal_ts,
                    atr=float_or_zero(row.get("atr_regime")),
                    action=REGIME_CHANGE,
                    payload=payload(row, action=REGIME_CHANGE),
                )
            )
        side = str(row.get("signal") or "")
        if side not in {"long", "short"}:
            continue
        output.append(
            Event(
                "signal",
                signal_ts,
                bid=float(row["close"]),
                ask=float(row["close"]),
                side=side,
                signal_id=str(row["signal_id"]),
                crossover_bar_ts=int(row["open_time_us"]) // 1000,
                signal_bar_ts=signal_ts,
                atr=float_or_zero(row.get("atr_regime")),
                action=ENTER_LONG if side == "long" else ENTER_SHORT,
                payload=payload(row, action=ENTER_LONG if side == "long" else ENTER_SHORT),
            )
        )
    return tuple(output)


def payload(row: dict[str, Any], *, action: str) -> dict[str, Any]:
    regime = str(row.get("regime") or "unknown")
    previous_regime = str(row.get("previous_regime") or "")
    momentum_pct = float_or_none(row.get("momentum_pct"))
    atr_pct = float_or_none(row.get("atr_pct"))
    confirmations = []
    if row.get("signal"):
        confirmations = ["regime", "ema_alignment", "momentum", "atr_gate"]
    momentum_state = "rising" if (momentum_pct or 0.0) > 0 else "falling" if (momentum_pct or 0.0) < 0 else "flat"
    return {
        "action": action,
        "regime": regime,
        "previous_regime": previous_regime,
        "atr": float_or_none(row.get("atr_regime")),
        "atr_pct": atr_pct,
        "momentum_pct": momentum_pct,
        "ema_fast": float_or_none(row.get("ema_fast")),
        "ema_slow": float_or_none(row.get("ema_slow")),
        "ema_regime": float_or_none(row.get("ema_regime")),
        "regimes": {
            "trend": {
                "kind": "ema_regime",
                "state": regime,
                "previous_state": previous_regime,
                "ema_regime": float_or_none(row.get("ema_regime")),
            },
            "volatility": {
                "kind": "atr_pct",
                "state": "active" if atr_pct is not None and atr_pct > 0 else "unknown",
                "atr": float_or_none(row.get("atr_regime")),
                "atr_pct": atr_pct,
            },
        },
        "momentum": {
            "kind": "close_change_pct",
            "state": momentum_state,
            "momentum_pct": momentum_pct,
        },
        "confirmation_count": int(row.get("confirmation_count") or 0),
        "confirmations": confirmations,
        "hurst_value": None,
        "tags": [value for value in (regime, action) if value],
    }


def float_or_none(value: object) -> float | None:
    if not isinstance(value, int | float):
        return None
    number = float(value)
    return number if isfinite(number) else None


def float_or_zero(value: object) -> float:
    number = float_or_none(value)
    return number if number is not None else 0.0


def chart_display(rows: tuple[dict[str, Any], ...], quote_ts: list[int]) -> list[dict[str, Any]]:
    if not rows:
        return []
    return [
        line_item("Momentum EMA Fast", ema_line(rows, "ema_fast", quote_ts), style_name="ema_fast"),
        line_item("Momentum EMA Slow", ema_line(rows, "ema_slow", quote_ts), style_name="ema_slow"),
        marker_item("Regime Change", regime_markers(rows, quote_ts), "regime_change", "signal_long"),
    ]


def ema_line(rows: tuple[dict[str, Any], ...], key: str, quote_ts: list[int]) -> list[list[float | None]]:
    output: list[list[float | None]] = []
    for row in rows:
        output.append([bucket_index(quote_ts, int(row["open_time_us"]) // 1000), float_or_none(row.get(key))])
    return output


def regime_markers(rows: tuple[dict[str, Any], ...], quote_ts: list[int]) -> list[dict[str, Any]]:
    markers = []
    for row in rows:
        if not row.get("regime_changed"):
            continue
        open_ts = int(row["open_time_us"]) // 1000
        markers.append(
            {
                "name": f"regime {row.get('regime')}",
                "kind": "regime_change",
                "value": [bucket_index(quote_ts, open_ts), round(float(row["close"]), 8)],
                "time": chart_time(open_ts),
                "event_time": chart_time(int(row["event_ts_us"]) // 1000),
            }
        )
    return markers
