from __future__ import annotations

from typing import Any

from ..chart_items import bucket_index, chart_time, marker_item
from ..config import BotConfig, ENTER_LONG, ENTER_SHORT, Event, executor_entry_price, is_entry_signal, require_section, require_text, signal_entry_side


KIND = "manual"
SIGNAL_LIST = {ENTER_LONG, ENTER_SHORT}
CAPABILITIES = {
    "signal_list": SIGNAL_LIST,
    "fields": {"atr", "action", "payload"},
    "payload_paths": {"*"},
}


def validate_params(raw: dict[str, Any]) -> None:
    signaler = require_section(raw, "signaler")
    if require_text(signaler, "signal_kind") != KIND:
        raise RuntimeError("manual signaler received non-manual config")


def load_data(config: BotConfig) -> tuple[Any, ...]:
    return ()


def calc_data(config: BotConfig, data: tuple[Any, ...]) -> tuple[dict[str, Any], ...]:
    return ()


def validate_calc(rows: tuple[dict[str, Any], ...]) -> None:
    return None


def signals(rows: tuple[dict[str, Any], ...]) -> tuple[Event, ...]:
    return ()


def chart_display(
    config: BotConfig,
    plan: object,
    quote_ts: list[int],
    signals: list[Event] | None = None,
    rows: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    markers = []
    for event in signals if signals is not None else [row for row in config.events if row.kind == "signal"]:
        if not is_entry_signal(event):
            continue
        side = signal_entry_side(event)
        price = signal_marker_price(event, side, quote_ts, rows, executor_entry_price(config))
        markers.append(
            {
                "name": f"{side} signal",
                "kind": "signal_long" if side == "long" else "signal_short",
                "value": [bucket_index(quote_ts, event.ts), round(price, 8)],
                "signal_id": event.signal_id,
                "time": chart_time(event.ts),
            }
        )
    return [
        marker_item("Long Signal", markers, "signal_long", "signal_long"),
        marker_item("Short Signal", markers, "signal_short", "signal_short"),
    ]


def signal_marker_price(event: Event, side: str, quote_ts: list[int], rows: list[dict[str, Any]] | None, fallback: float) -> float:
    index = bucket_index(quote_ts, event.ts)
    if rows and 0 <= index < len(rows):
        high = float(rows[index]["high"])
        low = float(rows[index]["low"])
        gap = max((high - low) * 0.72, high * 0.003)
        return low - gap if side == "long" else high + gap
    return (event.bid + event.ask) / 2 if event.bid > 0 and event.ask > 0 else fallback
