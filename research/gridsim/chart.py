from __future__ import annotations

from typing import Any

from .chart_items import chart_time
from .data import load_kline_volumes
from .executors.grid import chart_display as grid_chart_display
from .runner import RunOutput
from .signalers.manual import chart_display as manual_signaler_chart_display


def chart_payload(output: RunOutput) -> dict[str, Any]:
    rows = quote_rows(output)
    display = chart_display(output)
    return {
        "settings": chart_settings(),
        "categories": [row["time"] for row in rows],
        "ohlcv": rows,
        "candles": [[row["open"], row["close"], row["low"], row["high"]] for row in rows],
        "volumes": [row["volume"] for row in rows],
        "price_axis": price_axis(rows, display),
        "panels": [
            {"name": "gridbot", "title": f"GridBot {output.plan.side}", "bot": "gridbot"},
            {"name": "bot2", "title": "Second bot / hedge", "bot": "bot2"},
        ],
        "bots": {
            "gridbot": {
                "positions": [position.to_row() for position in output.ledger.positions.values()],
                "orders": [order.to_row() for order in output.ledger.orders],
                "fills": [fill.to_row() for fill in output.ledger.fills],
                "chart_display": display,
                "equity": equity_series(rows, output.config.account.starting_equity, output.ledger.fills),
            },
            "bot2": {
                "positions": [],
                "orders": [],
                "fills": [],
                "chart_display": [],
                "equity": equity_series(rows, output.config.account.starting_equity, []),
            },
        },
    }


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


def quote_rows(output: RunOutput) -> list[dict[str, Any]]:
    rows = []
    previous_mid: float | None = None
    for quote in sorted((event for event in output.config.events if event.kind == "quote"), key=lambda event: event.ts):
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
    bucket_ms = 3_600_000 if len(rows) > 5_000 else 0
    rows = aggregate_rows(rows, bucket_ms) if bucket_ms else rows
    return attach_real_volume(output, rows, bucket_ms)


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


def equity_series(rows: list[dict[str, Any]], starting_equity: float, fills: list[Any]) -> list[float]:
    ordered = sorted(fills, key=lambda fill: fill.ts)
    states: dict[str, list[float]] = {}
    equity = []
    fill_index = 0
    for row in rows:
        while fill_index < len(ordered) and ordered[fill_index].ts <= int(row["ts"]):
            fill = ordered[fill_index]
            qty, cash = states.setdefault(fill.position_id, [0.0, 0.0])
            if fill.side == "buy":
                qty += fill.qty
                cash -= fill.qty * fill.price + fill.fee
            else:
                qty -= fill.qty
                cash += fill.qty * fill.price - fill.fee
            states[fill.position_id] = [qty, cash]
            fill_index += 1
        pnl = sum(cash + qty * float(row["close"]) for qty, cash in states.values())
        equity.append(round(starting_equity + pnl, 8))
    return equity


def chart_settings() -> dict[str, Any]:
    return {
        "candles": {
            "upColor": "#22c55e",
            "downColor": "#ef4444",
            "upBorderColor": "#86efac",
            "downBorderColor": "#fca5a5",
        },
        "overlays": {
            "dash": "dashed",
            "default": {"color": "#94a3b8", "lineOpacity": 0.42, "boxOpacity": 0.75},
            "long": {"color": "#2dd4bf", "lineOpacity": 0.5, "boxOpacity": 0.8},
            "short": {"color": "#f59e0b", "lineOpacity": 0.5, "boxOpacity": 0.8},
        },
        "signals": {
            "longColor": "#38bdf8",
            "shortColor": "#fb7185",
        },
        "fills": {
            "entryColor": "#e5e7eb",
            "exitProfitColor": "#22c55e",
            "exitLossColor": "#ef4444",
        },
    }


def chart_display(output: RunOutput) -> list[dict[str, object]]:
    quote_ts = [row["ts"] for row in quote_rows(output)]
    return [
        *manual_signaler_chart_display(output.config, output.plan, quote_ts),
        *grid_chart_display(output, quote_ts),
    ]
