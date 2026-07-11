"""EMA cross signal calculation for the proof/runtime smoke path."""

from __future__ import annotations

from typing import Any

import polars as pl


def build_emacross_rows(
    hourly: pl.DataFrame,
    four_hour: pl.DataFrame,
    *,
    ema_fast: int = 9,
    ema_slow: int = 21,
    ema_regime: int = 200,
    atr_period: int = 10,
) -> tuple[dict[str, Any], ...]:
    """Return inspectable closed-bar signal rows."""
    hourly = hourly.sort("event_ts_us")
    four_hour = four_hour.sort("event_ts_us")
    four = four_hour.with_columns(
        pl.col("close").ewm_mean(span=ema_regime, adjust=False).alias("ema_regime"),
        true_range(four_hour).rolling_mean(atr_period).alias("atr_regime"),
    ).select("event_ts_us", "ema_regime", "atr_regime").set_sorted("event_ts_us")
    rows = hourly.with_columns(
        pl.col("close").ewm_mean(span=ema_fast, adjust=False).alias("ema_fast"),
        pl.col("close").ewm_mean(span=ema_slow, adjust=False).alias("ema_slow"),
    ).set_sorted("event_ts_us")
    rows = rows.with_columns((pl.col("ema_fast") - pl.col("ema_slow")).alias("ema_diff"))
    rows = rows.with_columns(pl.col("ema_diff").shift(1).alias("prev_ema_diff"))
    rows = rows.join_asof(four, on="event_ts_us", strategy="backward")
    rows = rows.with_columns(
        pl.when((pl.col("prev_ema_diff") <= 0) & (pl.col("ema_diff") > 0))
        .then(pl.lit("long"))
        .when((pl.col("prev_ema_diff") >= 0) & (pl.col("ema_diff") < 0))
        .then(pl.lit("short"))
        .otherwise(pl.lit(""))
        .alias("cross"),
    )
    rows = rows.with_columns(
        pl.when((pl.col("cross") == "long") & (pl.col("close") > pl.col("ema_regime")))
        .then(pl.lit("long"))
        .when((pl.col("cross") == "short") & (pl.col("close") < pl.col("ema_regime")))
        .then(pl.lit("short"))
        .otherwise(pl.lit(""))
        .alias("signal"),
        (pl.col("event_ts_us") * 1000).alias("ts_ns"),
    )
    rows = rows.with_columns(
        pl.when(pl.col("signal") != "")
        .then(pl.concat_str(pl.lit("emacross:"), pl.col("event_ts_us").cast(pl.Utf8), pl.lit(":"), pl.col("signal")))
        .otherwise(pl.lit(""))
        .alias("signal_id")
    )
    return tuple(
        rows.to_dicts()
    )


def check(previous_closed_bar: dict[str, Any]) -> dict[str, Any] | None:
    """Return a signal created by the previous closed bar, if any."""
    side = previous_closed_bar.get("signal", "")
    if side not in {"long", "short"}:
        return None
    return {
        "side": side,
        "signal_id": previous_closed_bar.get("signal_id", ""),
        "signal_ts_us": previous_closed_bar.get("event_ts_us"),
        "atr_regime": previous_closed_bar.get("atr_regime"),
    }


def true_range(frame: pl.DataFrame) -> pl.Series:
    prev_close = frame["close"].shift(1)
    high_low = frame["high"] - frame["low"]
    high_prev = (frame["high"] - prev_close).abs()
    low_prev = (frame["low"] - prev_close).abs()
    return pl.max_horizontal(high_low, high_prev, low_prev).fill_null(high_low)
