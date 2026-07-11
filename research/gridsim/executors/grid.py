from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..chart_items import box_points, bucket_index, chart_time, line_item, marker_item
from ..config import child_section, require_int, require_number, require_section, require_text
from ..metrics import duration_seconds, net_profit_pct, simple_apr_pct

if TYPE_CHECKING:
    from ..runner import RunOutput


KIND = "grid"


def validate_params(raw: dict[str, Any]) -> None:
    executor = require_section(raw, "executor")
    if require_text(executor, "executor_kind") != KIND:
        raise RuntimeError("grid executor received non-grid config")
    grid = child_section(executor, "executor", KIND)
    side = require_text(grid, "side")
    if side not in {"long", "short"}:
        raise RuntimeError("grid side must be long or short")
    if require_number(grid, "entry_price") <= 0:
        raise RuntimeError("grid entry_price must be > 0")
    if require_number(grid, "investment") <= 0:
        raise RuntimeError("grid investment must be > 0")
    if require_number(grid, "sigdir_pct") <= 0:
        raise RuntimeError("grid sigdir_pct must be > 0")
    if require_number(grid, "oppdir_pct") <= 0:
        raise RuntimeError("grid oppdir_pct must be > 0")
    has_sigdir_atr = "sigdir_atr_multiple" in grid
    has_oppdir_atr = "oppdir_atr_multiple" in grid
    if has_sigdir_atr != has_oppdir_atr:
        raise RuntimeError("grid ATR bounds need both sigdir_atr_multiple and oppdir_atr_multiple")
    if has_sigdir_atr:
        if require_number(grid, "sigdir_atr_multiple") <= 0:
            raise RuntimeError("grid sigdir_atr_multiple must be > 0")
        if require_number(grid, "oppdir_atr_multiple") <= 0:
            raise RuntimeError("grid oppdir_atr_multiple must be > 0")
    if require_int(grid, "levels") < 3:
        raise RuntimeError("grid levels must be >= 3")
    reserve_pct = float(grid.get("reserve_pct", 5.0))
    if reserve_pct < 0 or reserve_pct >= 100:
        raise RuntimeError("grid reserve_pct must be >= 0 and < 100")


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
    items.append({"kind": "label", "name": "BotRun", "data": overlays["labels"]})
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
    labels = []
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
        pnl = botrun_pnl(output, start_ts, end_ts)
        style = "profit" if pnl >= 0 else "loss"
        upper = max(levels)
        boxes.append({"style": style, "points": box_points(start_index, end_index, min(levels), upper)})
        lines.extend({"style": style, "points": [[start_index, level], [end_index, level]]} for level in levels)
        labels.append({"value": [start_index, upper], **botrun_label(index + 1, side, pnl, start_ts, end_ts, output.config.grid.investment), "style_name": style})
    return {"boxes": boxes, "lines": lines, "labels": labels}


def botrun_pnl(output: RunOutput, start_ts: int, stop_ts: int) -> float:
    return sum(
        position.realized_pnl
        for position in output.ledger.positions.values()
        if position.status == "closed" and start_ts <= int(position.opened_at or 0) <= stop_ts
    )


def botrun_label(number: int, side: str, pnl: float, start_ts: int, stop_ts: int, investment: float) -> dict[str, str]:
    rounded = round(pnl)
    pnl_class = "positive" if rounded >= 0 else "negative"
    profit_pct = net_profit_pct(pnl, investment)
    apr_pct = simple_apr_pct(profit_pct, duration_seconds(start_ts, stop_ts))
    profit_text = pct_text(profit_pct)
    apr_text = pct_text(apr_pct)
    return {
        "text": f"#{number} {side.title()} {rounded:+d} ({profit_text}) [{apr_text}]",
        "prefix": f"#{number} {side.title()}",
        "pnl_text": f"{rounded:+d}",
        "net_profit_text": f"({profit_text})",
        "apr_text": f"[{apr_text}]",
        "pnl_class": pnl_class,
    }


def pct_text(value: float | None) -> str:
    return "na" if value is None else f"{value:.2f}%"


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
