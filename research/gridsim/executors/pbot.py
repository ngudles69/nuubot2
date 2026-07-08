from __future__ import annotations

from typing import TYPE_CHECKING
from typing import Any

from ..chart_items import bucket_index, chart_time, line_item, marker_item
from ..config import child_section, executor_investment, require_number, require_section, require_text
from ..metrics import duration_seconds, net_profit_pct, simple_apr_pct

if TYPE_CHECKING:
    from ..runner import RunOutput


KIND = "pbot"


def validate_params(raw: dict[str, Any]) -> None:
    general = require_section(raw, "general")
    if bool(general.get("opp_executor", False)):
        raise RuntimeError("pbot does not support opp_executor")
    executor = require_section(raw, "executor")
    if require_text(executor, "executor_kind") != KIND:
        raise RuntimeError("pbot executor received non-pbot config")
    pbot = child_section(executor, "executor", KIND)
    side = require_text(pbot, "side")
    if side not in {"long", "short"}:
        raise RuntimeError("pbot side must be long or short")
    if require_number(pbot, "entry_price") <= 0:
        raise RuntimeError("pbot entry_price must be > 0")
    if require_number(pbot, "investment") <= 0:
        raise RuntimeError("pbot investment must be > 0")
    if require_number(pbot, "risk_pct") <= 0:
        raise RuntimeError("pbot risk_pct must be > 0")
    if require_number(pbot, "stop_loss_pct") <= 0:
        raise RuntimeError("pbot stop_loss_pct must be > 0")
    add_r = number_list(pbot.get("add_r_multiples"), "add_r_multiples")
    add_sizes = number_list(pbot.get("add_size_multipliers"), "add_size_multipliers")
    if len(add_r) != len(add_sizes):
        raise RuntimeError("pbot add_r_multiples and add_size_multipliers must have the same length")
    if sorted(add_r) != add_r or len(set(add_r)) != len(add_r):
        raise RuntimeError("pbot add_r_multiples must be unique and ascending")
    if any(value <= 0 for value in [*add_r, *add_sizes]):
        raise RuntimeError("pbot add values must be > 0")
    if float(pbot.get("trail_r_multiple", 1.0)) <= 0:
        raise RuntimeError("pbot trail_r_multiple must be > 0")


def number_list(value: Any, key: str) -> list[float]:
    if not isinstance(value, list) or not value:
        raise RuntimeError(f"missing {key}")
    output = []
    for item in value:
        if isinstance(item, bool) or not isinstance(item, int | float):
            raise RuntimeError(f"{key} must contain numbers")
        output.append(float(item))
    return output


def chart_display(output: RunOutput, quote_ts: list[int]) -> list[dict[str, Any]]:
    signals = executor_signal_markers(output, quote_ts)
    fills = order_markers(output, quote_ts)
    items = pyramid_level_items(output, quote_ts)
    items.append(marker_item("Executor Long", signals, "executor_long", "executor_long"))
    items.append(marker_item("Executor Short", signals, "executor_short", "executor_short"))
    items.append(marker_item("Entry", fills, "entry", "entry"))
    items.append(marker_item("Exit Profit", fills, "exit_profit", "exit_profit"))
    items.append(marker_item("Exit Loss", fills, "exit_loss", "exit_loss"))
    return items


def executor_signal_markers(output: RunOutput, quote_ts: list[int]) -> list[dict[str, Any]]:
    markers = []
    for row in output.events:
        if row.get("kind") != "executor_start":
            continue
        side = str(row.get("side") or getattr(output.plan, "side", "long"))
        price = float(row.get("entry") or getattr(output.plan, "entry_price", 0.0))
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


def pyramid_level_items(output: RunOutput, quote_ts: list[int]) -> list[dict[str, Any]]:
    events = sorted(output.events, key=lambda row: int(row.get("ts") or 0))
    starts = [row for row in events if row.get("kind") == "executor_start"]
    stops = [row for row in events if row.get("kind") == "executor_stop"]
    fallback_ts = max([*quote_ts, *(fill.ts for fill in output.ledger.fills)], default=0)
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
        start_index = bucket_index(quote_ts, start_ts)
        end_index = bucket_index(quote_ts, end_ts)
        pnl = botrun_pnl(output, start_ts, end_ts)
        style = "profit" if pnl >= 0 else "loss"
        side = str(start.get("side") or getattr(output.plan, "side", "long"))
        levels = [round(float(level), 8) for level in start.get("levels", [])]
        lines.extend({"kind": "line", "name": "Pbot Level", "points": [[start_index, level], [end_index, level]], "style_name": style} for level in levels)
        add_prices = [round(float(level), 8) for level in start.get("add_prices", [])]
        lines.extend({"kind": "line", "name": "Pbot Add", "points": [[start_index, level], [end_index, level]], "style_name": "profit"} for level in add_prices)
        stop_price = start.get("stop_price")
        if isinstance(stop_price, int | float):
            lines.append({"kind": "line", "name": "Pbot Initial Stop", "points": [[start_index, round(float(stop_price), 8)], [end_index, round(float(stop_price), 8)]], "style_name": "loss"})
        if levels:
            labels.append({"value": [start_index, max(levels)], **botrun_label(index + 1, side, pnl, start_ts, end_ts, executor_investment(output.config)), "style_name": style})
    items = [line_item(str(line["name"]), line["points"], style_name=str(line["style_name"])) for line in lines]
    items.append({"kind": "label", "name": "BotRun", "data": labels})
    return items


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
