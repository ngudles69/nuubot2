from __future__ import annotations

from typing import Any

from gridsim.chart_items import bucket_index, chart_time, marker_item
from gridsim.config import BotConfig
from gridsim.grid import GridPlan


def chart_display(config: BotConfig, plan: GridPlan, quote_ts: list[int]) -> list[dict[str, Any]]:
    markers = []
    for event in config.events:
        if event.kind != "signal":
            continue
        side = event.side if event.side in {"long", "short"} else plan.side
        markers.append(
            {
                "name": f"{side} signal",
                "kind": "signal_long" if side == "long" else "signal_short",
                "value": [bucket_index(quote_ts, event.ts), round(config.grid.entry_price, 8)],
                "signal_id": event.signal_id,
                "time": chart_time(event.ts),
            }
        )
    return [
        marker_item("Long Signal", markers, "signal_long", "signal_long"),
        marker_item("Short Signal", markers, "signal_short", "signal_short"),
    ]
