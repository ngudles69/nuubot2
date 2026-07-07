from __future__ import annotations

from typing import Any

from nuubot.executors.grid.grid import GridPlan

from ..chart_items import bucket_index, chart_time, marker_item
from ..config import BotConfig, Event


def chart_display(config: BotConfig, plan: GridPlan, quote_ts: list[int], signals: list[Event] | None = None) -> list[dict[str, Any]]:
    markers = []
    for event in signals if signals is not None else [row for row in config.events if row.kind == "signal"]:
        side = event.side if event.side in {"long", "short"} else plan.side
        price = (event.bid + event.ask) / 2 if event.bid > 0 and event.ask > 0 else config.grid.entry_price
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
