from __future__ import annotations

from typing import TYPE_CHECKING
from typing import Any

from ..chart_items import bucket_index, chart_time, line_item, marker_item
from ..config import child_section, executor_investment, require_number, require_section, require_text
from ..metrics import duration_seconds, net_profit_pct, simple_apr_pct

if TYPE_CHECKING:
    from ..runner import RunOutput


KIND = "tradebot"


def validate_params(raw: dict[str, Any]) -> None:
    general = require_section(raw, "general")
    if bool(general.get("opp_executor", False)):
        raise RuntimeError("tradebot does not support opp_executor")
    executor = require_section(raw, "executor")
    if require_text(executor, "executor_kind") != KIND:
        raise RuntimeError("tradebot executor received non-tradebot config")
    tradebot = child_section(executor, "executor", KIND)
    side = require_text(tradebot, "side")
    if side not in {"long", "short"}:
        raise RuntimeError("tradebot side must be long or short")
    if require_number(tradebot, "entry_price") <= 0:
        raise RuntimeError("tradebot entry_price must be > 0")
    if require_number(tradebot, "investment") <= 0:
        raise RuntimeError("tradebot investment must be > 0")
    if require_number(tradebot, "risk_pct") <= 0:
        raise RuntimeError("tradebot risk_pct must be > 0")
    if require_number(tradebot, "atr_multiple") <= 0:
        raise RuntimeError("tradebot atr_multiple must be > 0")
    if require_number(tradebot, "reward_r_multiple") <= 0:
        raise RuntimeError("tradebot reward_r_multiple must be > 0")
    if float(tradebot.get("stop_r_multiple", 1.0)) <= 0:
        raise RuntimeError("tradebot stop_r_multiple must be > 0")
    if float(tradebot.get("trail_r_multiple", 1.0)) <= 0:
        raise RuntimeError("tradebot trail_r_multiple must be > 0")


def chart_display(output: RunOutput, quote_ts: list[int]) -> list[dict[str, Any]]:
    events = sorted(output.events, key=lambda row: int(row.get("ts") or 0))
    starts = [row for row in events if row.get("kind") == "executor_start"]
    stops = [row for row in events if row.get("kind") == "executor_stop"]
    fills = order_markers(output, quote_ts)
    lines = []
    labels = []
    fallback_ts = max([*quote_ts, *(fill.ts for fill in output.ledger.fills)], default=0)
    for index, start in enumerate(starts):
        start_ts = int(start["ts"])
        next_start_ts = int(starts[index + 1]["ts"]) if index + 1 < len(starts) else None
        stop = next(
            (
                row
                for row in stops
                if int(row["ts"]) > start_ts and (next_start_ts is None or int(row["ts"]) <= next_start_ts)
            ),
            None,
        )
        end_ts = int(stop["ts"]) if stop else next_start_ts or fallback_ts or start_ts
        start_index = bucket_index(quote_ts, start_ts)
        end_index = bucket_index(quote_ts, end_ts)
        pnl = botrun_pnl(output, start_ts, end_ts)
        style = "profit" if pnl >= 0 else "loss"
        side = str(start.get("side") or getattr(output.plan, "side", "long"))
        for name, key, line_style in (
            ("Tradebot Stop", "stop_price", "loss"),
            ("Tradebot Target", "target_price", "profit"),
        ):
            value = start.get(key)
            if isinstance(value, int | float):
                lines.append(line_item(name, [[start_index, round(float(value), 8)], [end_index, round(float(value), 8)]], style_name=line_style))
        entry = start.get("entry")
        if isinstance(entry, int | float):
            labels.append(
                {
                    "value": [start_index, round(float(entry), 8)],
                    **botrun_label(index + 1, side, pnl, start_ts, end_ts, executor_investment(output.config)),
                    "style_name": style,
                }
            )
    return [
        marker_item("Executor Long", executor_signal_markers(output, quote_ts), "executor_long", "executor_long"),
        marker_item("Executor Short", executor_signal_markers(output, quote_ts), "executor_short", "executor_short"),
        marker_item("Entry", fills, "entry", "entry"),
        marker_item("Exit Profit", fills, "exit_profit", "exit_profit"),
        marker_item("Exit Loss", fills, "exit_loss", "exit_loss"),
        *lines,
        {"kind": "label", "name": "BotRun", "data": labels},
    ]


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
    return {
        "text": f"#{number} {side.title()} {rounded:+d} ({pct_text(profit_pct)}) [{pct_text(apr_pct)}]",
        "prefix": f"#{number} {side.title()}",
        "pnl_text": f"{rounded:+d}",
        "net_profit_text": f"({pct_text(profit_pct)})",
        "apr_text": f"[{pct_text(apr_pct)}]",
        "pnl_class": pnl_class,
    }


def pct_text(value: float | None) -> str:
    return "na" if value is None else f"{value:.2f}%"


def fill_marker_kind(role: str, pnl: float) -> str:
    if role == "entry":
        return "entry"
    return "exit_profit" if pnl >= 0 else "exit_loss"
