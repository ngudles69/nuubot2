from __future__ import annotations

from typing import TYPE_CHECKING
from typing import Any

from .pbot import botrun_label, botrun_pnl, fill_marker_kind, order_markers
from ..chart_items import bucket_index, chart_time, line_item, marker_item
from ..config import child_section, executor_investment, require_number, require_section, require_text

if TYPE_CHECKING:
    from ..runner import RunOutput


KIND = "pyramidbot"


def validate_params(raw: dict[str, Any]) -> None:
    general = require_section(raw, "general")
    if bool(general.get("opp_executor", False)):
        raise RuntimeError("pyramidbot does not support opp_executor")
    executor = require_section(raw, "executor")
    if require_text(executor, "executor_kind") != KIND:
        raise RuntimeError("pyramidbot executor received non-pyramidbot config")
    cfg = child_section(executor, "executor", KIND)
    side = require_text(cfg, "side")
    if side not in {"long", "short"}:
        raise RuntimeError("pyramidbot side must be long or short")
    for key in ("entry_price", "investment", "risk_pct", "atr_multiple"):
        if require_number(cfg, key) <= 0:
            raise RuntimeError(f"pyramidbot {key} must be > 0")
    add_r = number_list(cfg.get("add_r_multiples"), "add_r_multiples")
    add_sizes = number_list(cfg.get("add_size_multipliers"), "add_size_multipliers")
    if len(add_r) != len(add_sizes):
        raise RuntimeError("pyramidbot add_r_multiples and add_size_multipliers must have the same length")
    if sorted(add_r) != add_r or len(set(add_r)) != len(add_r):
        raise RuntimeError("pyramidbot add_r_multiples must be unique and ascending")
    if any(value <= 0 for value in [*add_r, *add_sizes]):
        raise RuntimeError("pyramidbot add values must be > 0")
    if float(cfg.get("trail_r_multiple", 1.0)) <= 0:
        raise RuntimeError("pyramidbot trail_r_multiple must be > 0")
    if float(cfg.get("min_notional", 10.0)) <= 0:
        raise RuntimeError("pyramidbot min_notional must be > 0")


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
    fills = order_markers(output, quote_ts)
    items = pyramid_level_items(output, quote_ts)
    items.append(marker_item("Executor Long", executor_signal_markers(output, quote_ts), "executor_long", "executor_long"))
    items.append(marker_item("Executor Short", executor_signal_markers(output, quote_ts), "executor_short", "executor_short"))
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
        for level in [round(float(value), 8) for value in start.get("levels", [])]:
            lines.append({"name": "Pyramid Level", "points": [[start_index, level], [end_index, level]], "style_name": style})
        for level in [round(float(value), 8) for value in start.get("add_prices", [])]:
            lines.append({"name": "Pyramid Add", "points": [[start_index, level], [end_index, level]], "style_name": "profit"})
        stop_price = start.get("stop_price")
        if isinstance(stop_price, int | float):
            lines.append({"name": "Pyramid Initial Stop", "points": [[start_index, round(float(stop_price), 8)], [end_index, round(float(stop_price), 8)]], "style_name": "loss"})
        entry = start.get("entry")
        if isinstance(entry, int | float):
            labels.append({"value": [start_index, round(float(entry), 8)], **botrun_label(index + 1, side, pnl, start_ts, end_ts, executor_investment(output.config)), "style_name": style})
    items = [line_item(str(line["name"]), line["points"], style_name=str(line["style_name"])) for line in lines]
    items.append({"kind": "label", "name": "BotRun", "data": labels})
    return items
