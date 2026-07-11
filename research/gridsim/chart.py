from __future__ import annotations

from math import isfinite
from typing import Any

from nuubot.core.chart_settings import chart_settings as shared_chart_settings

from .account_series import account_series
from .chart_items import chart_time
from .data import load_kline_candles, load_kline_volumes, timeframe_to_us
from .executor_registry import executor_family, runtime_executor_family
from .executors.grid import chart_display as grid_chart_display
from .executors.pbot import chart_display as pbot_chart_display
from .executors.pyramidbot import chart_display as pyramidbot_chart_display
from .executors.tradebot import chart_display as tradebot_chart_display
from .runner import RunOutput
from .signalers.emacross import chart_display as emacross_signaler_chart_display
from .signalers.manual import chart_display as manual_signaler_chart_display
from .signalers.momregime import chart_display as momregime_signaler_chart_display


CHART_TIMEFRAMES = ("15m", "1h", "4h", "1d")
DEFAULT_CHART_TIMEFRAME = "1h"


def chart_payload(output: RunOutput) -> dict[str, Any]:
    views = {timeframe: chart_view_payload(output, timeframe) for timeframe in CHART_TIMEFRAMES}
    default = views[DEFAULT_CHART_TIMEFRAME]
    return {
        **default,
        "settings": chart_settings(),
        "default_timeframe": DEFAULT_CHART_TIMEFRAME,
        "timeframes": [{"id": key, "label": key, "candles": len(view["ohlcv"])} for key, view in views.items()],
        "views": views,
    }


def chart_view_payload(output: RunOutput, timeframe: str) -> dict[str, Any]:
    rows = chart_rows(output, timeframe)
    quote_ts = [row["ts"] for row in rows]
    executors = output.executors()
    bot_displays = {
        executor.name: executor_display(output, executor, rows, quote_ts)
        for executor in executors
    }
    display = [item for items in bot_displays.values() for item in items]
    bots = {}
    for executor in executors:
        account = account_series(rows, output.config.account.starting_equity, executor.ledger)
        bots[executor.name] = {
            "positions": [position.to_row() for position in executor.ledger.positions.values()],
            "orders": [order.to_row() for order in executor.ledger.orders],
            "fills": [fill.to_row() for fill in executor.ledger.fills],
            "chart_display": bot_displays[executor.name],
            "balance": account["balance"],
            "equity": account["equity"],
        }
    return {
        "timeframe": timeframe,
        "label": timeframe,
        "categories": [row["time"] for row in rows],
        "ohlcv": rows,
        "candles": [[row["open"], row["close"], row["low"], row["high"]] for row in rows],
        "volumes": [row["volume"] for row in rows],
        "price_axis": price_axis(rows, display),
        "panels": [{"name": executor.name, "title": executor.title, "bot": executor.name} for executor in executors],
        "bots": bots,
    }


def executor_display(output: RunOutput, executor: Any, rows: list[dict[str, Any]], quote_ts: list[int]) -> list[dict[str, object]]:
    view = RunOutput(output.config, executor.plan, executor.ledger, executor.events, signals=output.signals)
    items: list[dict[str, object]] = []
    items.extend(signaler_display(output, executor, rows, quote_ts))
    family = runtime_executor_family(str(output.config.raw["executor"]["executor_kind"]), str(executor.name))
    if family == "pbot":
        items.extend(pbot_chart_display(view, quote_ts))
    elif family == "pyramidbot":
        items.extend(pyramidbot_chart_display(view, quote_ts))
    elif family == "tradebot":
        items.extend(tradebot_chart_display(view, quote_ts))
    else:
        items.extend(grid_chart_display(view, quote_ts))
    return items


def signaler_display(output: RunOutput, executor: Any, rows: list[dict[str, Any]], quote_ts: list[int]) -> list[dict[str, object]]:
    items: list[dict[str, object]] = []
    if output.config.signaler.signal_kind == "emacross":
        items.extend(
            emacross_signaler_chart_display(
                output.signaler_rows,
                quote_ts,
                output.config.signaler.ema_fast,
                output.config.signaler.ema_slow,
            )
        )
    elif output.config.signaler.signal_kind == "momregime":
        items.extend(momregime_signaler_chart_display(output.signaler_rows, quote_ts))
    items.extend(manual_signaler_chart_display(output.config, executor.plan, quote_ts, output.signals, rows))
    return items


def price_axis(rows: list[dict[str, Any]], display: list[dict[str, object]]) -> dict[str, float]:
    prices = [float(row["low"]) for row in rows] + [float(row["high"]) for row in rows]
    for item in display:
        for key in ("points", "data"):
            for point in item.get(key, []):  # type: ignore[union-attr]
                if isinstance(point, list | tuple) and len(point) >= 2 and isinstance(point[1], int | float):
                    prices.append(float(point[1]))
    if not prices:
        return {"min": 0.0, "max": 1.0}
    low, high = min(prices), max(prices)
    pad = (high - low) * 0.04 or max(abs(high) * 0.01, 1.0)
    return {"min": round(low - pad, 8), "max": round(high + pad, 8)}


def chart_rows(output: RunOutput, timeframe: str) -> list[dict[str, Any]]:
    if output.config.data is not None:
        frame = load_kline_candles(output.config.symbol, output.config.start, output.config.end, output.config.data, timeframe)
        rows = [
            {
                "time": chart_time(int(row["open_time_us"])),
                "ts": int(row["open_time_us"]) // 1000,
                "open": round(float(row["open"]), 8),
                "high": round(float(row["high"]), 8),
                "low": round(float(row["low"]), 8),
                "close": round(float(row["close"]), 8),
                "volume": round(float(row["volume"]), 8),
            }
            for row in frame.to_dicts()
        ]
        validate_ohlc_rows(rows, [])
        return rows
    return quote_rows(output, timeframe_to_us(timeframe) // 1000)


def quote_rows(output: RunOutput, bucket_ms: int | None = None) -> list[dict[str, Any]]:
    rows = []
    previous_mid: float | None = None
    quotes = sorted((event for event in output.config.events if event.kind == "quote"), key=lambda event: event.ts)
    for quote in quotes:
        mid = (quote.bid + quote.ask) / 2
        open_price = previous_mid if previous_mid is not None else mid
        close_price = mid
        rows.append(
            {
                "time": chart_time(quote.ts),
                "ts": quote.ts,
                "open": round(open_price, 8),
                "high": round(max(open_price, close_price, quote.bid, quote.ask), 8),
                "low": round(min(open_price, close_price, quote.bid, quote.ask), 8),
                "close": round(close_price, 8),
                "volume": 0.0,
                "bid": quote.bid,
                "ask": quote.ask,
            }
        )
        previous_mid = mid
    if bucket_ms is None:
        bucket_ms = 3_600_000 if len(rows) > 5_000 else 0
    rows = aggregate_rows(rows, bucket_ms) if bucket_ms else rows
    validate_ohlc_rows(rows, quotes)
    return attach_real_volume(output, rows, bucket_ms)


def validate_ohlc_rows(rows: list[dict[str, Any]], quotes: list[Any]) -> None:
    if not rows:
        return
    quote_prices = [float(value) for quote in quotes for value in (quote.bid, quote.ask)]
    quote_min = min(quote_prices) if quote_prices else None
    quote_max = max(quote_prices) if quote_prices else None
    for row in rows:
        values = {key: float(row[key]) for key in ("open", "high", "low", "close")}
        if any(not isfinite(value) or value <= 0 for value in values.values()):
            raise RuntimeError(f"invalid chart OHLC at {row['time']}: {values}")
        if (
            values["low"] > values["high"]
            or not values["low"] <= values["open"] <= values["high"]
            or not values["low"] <= values["close"] <= values["high"]
        ):
            raise RuntimeError(f"inconsistent chart OHLC at {row['time']}: {values}")
        if quote_min is not None and quote_max is not None and (values["low"] < quote_min or values["high"] > quote_max):
            raise RuntimeError(
                f"chart OHLC outside source quote range at {row['time']}: "
                f"{values}, quote_min={quote_min}, quote_max={quote_max}"
            )


def attach_real_volume(output: RunOutput, rows: list[dict[str, Any]], bucket_ms: int) -> list[dict[str, Any]]:
    data = output.config.data
    if data is None or bucket_ms <= 0:
        return rows
    volumes = load_kline_volumes(output.config.symbol, output.config.start, output.config.end, data, bucket_ms)
    if not volumes:
        return rows
    return [{**row, "volume": round(volumes.get(int(row["ts"]), 0.0), 8)} for row in rows]


def aggregate_rows(rows: list[dict[str, Any]], bucket_ms: int) -> list[dict[str, Any]]:
    buckets: dict[int, dict[str, Any]] = {}
    for row in rows:
        bucket_ts = int(row["ts"]) // bucket_ms * bucket_ms
        current = buckets.get(bucket_ts)
        if current is None:
            buckets[bucket_ts] = {
                "time": chart_time(bucket_ts),
                "ts": bucket_ts,
                "open": row["open"],
                "high": row["high"],
                "low": row["low"],
                "close": row["close"],
                "volume": float(row.get("volume") or 0.0),
                "bid": row["bid"],
                "ask": row["ask"],
            }
            continue
        current["high"] = max(float(current["high"]), float(row["high"]))
        current["low"] = min(float(current["low"]), float(row["low"]))
        current["close"] = row["close"]
        current["volume"] = float(current["volume"]) + float(row.get("volume") or 0.0)
        current["bid"] = row["bid"]
        current["ask"] = row["ask"]
    return list(buckets.values())


def chart_settings() -> dict[str, Any]:
    settings = shared_chart_settings()
    settings["signals"]["longColor"] = settings["signals"]["bullColor"]
    settings["signals"]["shortColor"] = settings["signals"]["bearColor"]
    settings["overlays"]["profit"] = {**settings["overlays"]["long"], "color": "#22c55e"}
    settings["overlays"]["loss"] = {**settings["overlays"]["short"], "color": "#ef4444"}
    settings["equity"]["balanceColor"] = "#0000ff"
    settings["equity"]["equityColor"] = "#008000"
    settings["equity"]["balanceStep"] = "end"
    return settings


def chart_display(output: RunOutput) -> list[dict[str, object]]:
    rows = quote_rows(output)
    quote_ts = [row["ts"] for row in rows]
    family = executor_family(str(output.config.raw["executor"]["executor_kind"]))
    if family == "pbot":
        executor_chart_display = pbot_chart_display
    elif family == "pyramidbot":
        executor_chart_display = pyramidbot_chart_display
    elif family == "tradebot":
        executor_chart_display = tradebot_chart_display
    else:
        executor_chart_display = grid_chart_display
    return [
        *signaler_display(output, output, rows, quote_ts),
        *executor_chart_display(output, quote_ts),
    ]
