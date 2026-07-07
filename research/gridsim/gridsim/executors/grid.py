from __future__ import annotations

from typing import Any

from gridsim.chart_items import box_points, bucket_index, chart_time, line_item, marker_item
from gridsim.runner import RunOutput


def chart_display(output: RunOutput, quote_ts: list[int]) -> list[dict[str, Any]]:
    signals = executor_signal_markers(output, quote_ts)
    fills = order_markers(output, quote_ts)
    items = overlay_items(grid_overlays(output, quote_ts))
    items.append(marker_item("Executor Long", signals, "executor_long", "executor_long"))
    items.append(marker_item("Executor Short", signals, "executor_short", "executor_short"))
    items.append(marker_item("Entry", fills, "entry", "entry"))
    items.append(marker_item("Exit Profit", fills, "exit_profit", "exit_profit"))
    items.append(marker_item("Exit Loss", fills, "exit_loss", "exit_loss"))
    return items


def overlay_items(overlays: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    items = [
        {"kind": "box", "name": "Grid Bounds", "points": box["points"], "style_name": box.get("style", "default")}
        for box in overlays["boxes"]
    ]
    items.extend(line_item("Grid Level", line["points"], style_name=line.get("style", "default")) for line in overlays["lines"])
    return items


def executor_signal_markers(output: RunOutput, quote_ts: list[int]) -> list[dict[str, Any]]:
    markers = []
    for row in output.events:
        if row.get("kind") != "executor_start":
            continue
        side = str(row.get("side") or output.plan.side)
        price = float(row.get("entry") or output.config.grid.entry_price)
        ts = int(row["ts"])
        markers.append(
            {
                "name": f"executor {side}",
                "kind": "executor_long" if side == "long" else "executor_short",
                "value": [bucket_index(quote_ts, ts), round(price, 8)],
                "time": chart_time(ts),
            }
        )
    return markers


def grid_overlays(output: RunOutput, quote_ts: list[int]) -> dict[str, list[dict[str, Any]]]:
    events = sorted(output.events, key=lambda row: int(row.get("ts") or 0))
    starts = [row for row in events if row.get("kind") == "executor_start"]
    stops = [row for row in events if row.get("kind") == "executor_stop"]
    fallback_ts = max([*quote_ts, *(fill.ts for fill in output.ledger.fills)], default=0)
    boxes = []
    lines = []
    for index, start in enumerate(starts):
        start_ts = int(start["ts"])
        next_start_ts = int(starts[index + 1]["ts"]) if index + 1 < len(starts) else None
        stop_ts = next(
            (
                int(row["ts"])
                for row in stops
                if int(row["ts"]) > start_ts and (next_start_ts is None or int(row["ts"]) <= next_start_ts)
            ),
            None,
        )
        end_ts = stop_ts or next_start_ts or fallback_ts or start_ts
        side = str(start.get("side") or output.plan.side)
        levels = [round(float(level), 8) for level in start.get("levels", [])]
        if len(levels) < 2:
            continue
        start_index = bucket_index(quote_ts, start_ts)
        end_index = bucket_index(quote_ts, end_ts)
        style = side if side in {"long", "short"} else "default"
        boxes.append({"style": style, "points": box_points(start_index, end_index, min(levels), max(levels))})
        lines.extend({"style": style, "points": [[start_index, level], [end_index, level]]} for level in levels)
    return {"boxes": boxes, "lines": lines}


def order_markers(output: RunOutput, quote_ts: list[int]) -> list[dict[str, Any]]:
    orders = {order.order_id: order for order in output.ledger.orders}
    markers = []
    for fill in output.ledger.fills:
        order = orders[fill.order_id]
        pnl = output.ledger.positions[fill.position_id].realized_pnl
        role = "entry" if order.role == "entry" else "exit"
        markers.append(
            {
                "name": role,
                "kind": fill_marker_kind(role, pnl),
                "value": [bucket_index(quote_ts, fill.ts), round(fill.price, 8)],
                "position_id": fill.position_id,
                "order_id": fill.order_id,
                "side": fill.side,
                "time": chart_time(fill.ts),
            }
        )
    return markers


def fill_marker_kind(role: str, pnl: float) -> str:
    if role == "entry":
        return "entry"
    return "exit_profit" if pnl >= 0 else "exit_loss"
