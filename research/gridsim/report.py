from __future__ import annotations

from datetime import UTC, datetime
from html import escape
import json
from pathlib import Path
import shutil
from statistics import mean, pstdev

from .chart import chart_display, chart_payload
from .runner import RunOutput


def write_result(run_dir: Path, template_path: Path, output: RunOutput, command: list[str], timing_seconds: float) -> dict[str, object]:
    run_dir.mkdir(parents=True, exist_ok=True)
    run_id = run_dir.name
    config_file = "config.toml"
    json_file = f"{run_id}.json"
    report_file = f"{run_id}.html"
    db_file = f"{run_id}.db"
    config_path = run_dir / config_file
    if template_path.resolve() != config_path.resolve():
        shutil.copyfile(template_path, config_path)
    stats = stats_row(output)
    payload: dict[str, object] = {
        "schema": 1,
        "created_at": datetime.now(UTC).isoformat(),
        "command": command,
        "run_id": run_id,
        "report_file": report_file,
        "json_file": json_file,
        "config_file": config_file,
        "db_file": db_file,
        "config": output.config.raw,
        "stats": stats,
        "timing_seconds": round(timing_seconds, 6),
        "chart_display": chart_display(output),
        "chart": chart_payload(output),
        "events": output.events,
    }
    (run_dir / json_file).write_text(json.dumps(payload, indent=2), encoding="utf-8")
    html = report_html(output, payload)
    (run_dir / report_file).write_text(html, encoding="utf-8")
    return {"run_dir": str(run_dir), "report_file": report_file, "json_file": json_file, "config_file": config_file, "db_file": db_file, "stats": stats, "timing_seconds": payload["timing_seconds"]}


def stats_row(output: RunOutput) -> dict[str, object]:
    positions = [position for executor in output.executors() for position in executor.ledger.positions.values()]
    closed = [position for position in positions if position.status == "closed"]
    wins = [position for position in closed if position.realized_pnl > 0]
    losses = [position for position in closed if position.realized_pnl < 0]
    orders = [order for executor in output.executors() for order in executor.ledger.orders]
    fills = [fill for executor in output.executors() for fill in executor.ledger.fills]
    net = sum(executor.ledger.realized_pnl() for executor in output.executors())
    fees = sum(fill.fee for fill in fills)
    return {
        "bot": "combined",
        "positions": len(positions),
        "closed_positions": len(closed),
        "orders": len(orders),
        "fills": len(fills),
        "wins": len(wins),
        "losses": len(losses),
        "net_pnl": round(net, 8),
        "fees": round(fees, 8),
        "ending_equity": round(output.config.account.starting_equity + net, 8),
    }


def report_id(run_id: str) -> str:
    parts = run_id.split("_")
    if len(parts) > 1 and parts[0] == "bot" and parts[1].isdigit():
        return parts[1]
    return run_id


def label(value: object) -> str:
    text = str(value or "").replace("_", " ").replace("-", " ").strip()
    return text.title() if text else ""


def report_labels(output: RunOutput) -> tuple[str, str, str]:
    raw = output.config.raw
    risk = label(raw.get("risk", {}).get("risk_kind") if isinstance(raw.get("risk"), dict) else "") or "Research"
    signaler = label(raw.get("signaler", {}).get("signal_kind") if isinstance(raw.get("signaler"), dict) else "") or "Manual"
    executor = label(raw.get("executor", {}).get("executor_kind") if isinstance(raw.get("executor"), dict) else "")
    executor = {"Grid": "Gridbot", "Trade": "Tradebot"}.get(executor, executor or "Gridbot")
    return risk, signaler, executor


def report_title(run_id: str, output: RunOutput) -> str:
    risk, signaler, executor = report_labels(output)
    return (
        f"Report: #{report_id(run_id)} - {risk} {signaler} {executor} "
        f"{output.config.symbol} {output.config.start} to {output.config.end} ({duration_label(output)})"
    )


def duration_label(output: RunOutput) -> str:
    try:
        start = datetime.fromisoformat(output.config.start)
        end = datetime.fromisoformat(output.config.end)
        seconds = max(0, int((end - start).total_seconds()))
    except ValueError:
        quotes = [event.ts for event in output.config.events if event.kind == "quote"]
        seconds = max(quotes) - min(quotes) if quotes else 0
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, seconds = divmod(rem, 60)
    parts: list[str] = []
    if days:
        parts.append(f"{days}d")
    if hours:
        parts.append(f"{hours}h")
    if minutes:
        parts.append(f"{minutes}m")
    if seconds and not days:
        parts.append(f"{seconds}s")
    return " ".join(parts) or "0m"


def fmt(value: object, digits: int = 2) -> str:
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return f"{value:,.{digits}f}"
    return str(value)


def fmt_pct(value: object) -> str:
    return "na" if value is None else f"{float(value):.2f}%"


def sign_class(value: object) -> str:
    try:
        return "positive" if float(value) >= 0 else "negative"
    except (TypeError, ValueError):
        return ""


def metric_value(value: object, kind: str = "text") -> str:
    if value is None:
        return '<span class="na">na</span>'
    if kind == "pnl":
        return f'<span class="{sign_class(value)}">{escape(fmt(float(value), 2))}</span>'
    if kind == "pct":
        return f"<span>{escape(fmt_pct(value))}</span>"
    if kind == "good_pct":
        return f'<span class="positive">{escape(fmt_pct(value))}</span>'
    if kind == "bad_pct":
        cls = "positive" if float(value) == 0 else "negative"
        return f'<span class="{cls}">{escape(fmt_pct(value))}</span>'
    if kind == "risk":
        cls = "positive" if float(value) == 0 else "negative"
        return f'<span class="{cls}">{escape(fmt(float(value), 2))}</span>'
    if kind == "risk_pct":
        cls = "positive" if float(value) == 0 else "negative"
        return f'<span class="{cls}">{escape(fmt_pct(value))}</span>'
    if kind == "num":
        return f'<span>{escape(fmt(value, 2))}</span>'
    if kind == "int":
        return f'<span>{escape(f"{int(value):,}")}</span>'
    return f"<span>{escape(str(value))}</span>"


def metric_row(name: str, value: object, kind: str = "text") -> str:
    return f'<div class="metric-row"><span class="metric-label">{escape(name)}</span><span class="metric-value">{metric_value(value, kind)}</span></div>'


def metric_card(title: str, rows: list[tuple[str, object, str]]) -> str:
    return f'<div class="summary-card"><div class="summary-title">{escape(title)}</div>' + "".join(metric_row(*row) for row in rows) + "</div>"


def table_filter(table_id: str) -> str:
    return f'<input class="table-filter" data-table="{escape(table_id)}" placeholder="Filter table">'


def class_attr(cls: str) -> str:
    return f' class="{escape(cls)}"' if cls else ""


def cell(value: object, tag: str = "td", attrs: str = "", cls: str = "") -> str:
    return f"<{tag}{class_attr(cls)}{attrs}>{escape(str(value))}</{tag}>"


def raw_cell(value: str, tag: str = "td", attrs: str = "", cls: str = "") -> str:
    return f"<{tag}{class_attr(cls)}{attrs}>{value}</{tag}>"


def num_cell(value: object, digits: int = 2) -> str:
    return cell(fmt(float(value), digits) if isinstance(value, int | float) else value, cls="num")


def pnl_cell(value: object) -> str:
    return raw_cell(metric_value(value, "pnl"), cls="num")


def header_cell(header: str | tuple[str, str]) -> str:
    label_text, cls = header if isinstance(header, tuple) else (header, "")
    attrs = ' data-sort="1"' if label_text else ""
    return cell(label_text, "th", attrs, cls)


def sortable_table(table_id: str, title: str, headers: list[str | tuple[str, str]], body: str, heading: str = "h3", toggle_target: str = "") -> str:
    head = "".join(header_cell(header) for header in headers)
    toggle = toggle_button(toggle_target) if toggle_target else ""
    table = f'<table id="{escape(table_id)}" class="report-table"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'
    content = f'<div id="{escape(toggle_target)}" class="detail-row hidden">{table}</div>' if toggle_target else table
    return (
        f'<div class="table-heading"><{heading}>{toggle}{escape(title)}</{heading}>'
        f"{table_filter(table_id)}</div>{content}"
    )


def toggle_button(target: str) -> str:
    return f'<button class="toggle" data-target="{escape(target)}" aria-label="Toggle row">&gt;</button>'


def detail_row(target: str, colspan: int, content: str) -> str:
    return f'<tr id="{escape(target)}" class="detail-row hidden"><td colspan="{colspan}">{content}</td></tr>'


def pct(part: float, total: float) -> float | None:
    return None if total == 0 else part / total * 100


def ratio(top: float, bottom: float) -> float | None:
    return None if bottom == 0 else top / bottom


def streak(values: list[float], want_win: bool) -> int:
    best = current = 0
    for value in values:
        match = value > 0 if want_win else value < 0
        current = current + 1 if match else 0
        best = max(best, current)
    return best


def simple_sharpe(values: list[float]) -> float | None:
    if len(values) < 2:
        return None
    stdev = pstdev(values)
    return None if stdev == 0 else mean(values) / stdev * (len(values) ** 0.5)


def drawdown_stats(values: list[float], starting_equity: float) -> dict[str, object]:
    if not values:
        return {"max": None, "max_pct": None, "total": None, "average": None, "longest": None}
    equity = starting_equity
    peak = starting_equity
    drawdowns: list[float] = []
    longest = current = 0
    for value in values:
        equity += value
        peak = max(peak, equity)
        drawdown = peak - equity
        if drawdown > 0:
            current += 1
            drawdowns.append(drawdown)
        else:
            current = 0
        longest = max(longest, current)
    max_drawdown = max(drawdowns) if drawdowns else 0.0
    return {
        "max": max_drawdown,
        "max_pct": pct(max_drawdown, peak),
        "total": sum(drawdowns),
        "average": mean(drawdowns) if drawdowns else 0.0,
        "longest": longest,
    }


def side_summary(positions: list[object], side: str) -> list[tuple[str, object, str]]:
    selected = [position for position in positions if position.side == side]
    closed = [position for position in selected if position.status == "closed"]
    pnls = [position.realized_pnl for position in closed]
    wins = [value for value in pnls if value > 0]
    losses = [value for value in pnls if value < 0]
    if not selected:
        return [(f"{side.title()}s", 0, "int"), ("Win %", None, "good_pct"), ("Net Profit", None, "pnl"), ("Average Profit", None, "pnl"), ("Max DD", None, "risk"), ("Profit Factor", None, "num"), ("Sharpe Ratio", None, "num")]
    drawdown = drawdown_stats(pnls, 0.0)
    return [
        (f"{side.title()}s", len(selected), "int"),
        ("Win %", pct(len(wins), len(closed)), "good_pct"),
        ("Net Profit", sum(pnls), "pnl"),
        ("Average Profit", mean(pnls) if pnls else None, "pnl"),
        ("Max DD", drawdown["max"], "risk"),
        ("Profit Factor", ratio(sum(wins), abs(sum(losses))), "num"),
        ("Sharpe Ratio", simple_sharpe(pnls), "num"),
    ]


def summary_cards(output: RunOutput, stats: dict[str, object], payload: dict[str, object]) -> str:
    positions = sorted((position for executor in output.executors() for position in executor.ledger.positions.values()), key=lambda item: (item.closed_at or item.opened_at or 0, item.position_id))
    closed = [position for position in positions if position.status == "closed"]
    pnls = [position.realized_pnl for position in closed]
    wins = [value for value in pnls if value > 0]
    losses = [value for value in pnls if value < 0]
    flats = [value for value in pnls if value == 0]
    gross_profit = sum(wins)
    gross_loss = sum(losses)
    net = float(stats["net_pnl"])
    starting_equity = output.config.account.starting_equity
    drawdown = drawdown_stats(pnls, starting_equity)
    starts = [event for executor in output.executors() for event in executor.events if event.get("kind") == "executor_start"]
    orders = [order for executor in output.executors() for order in executor.ledger.orders]
    canceled = [order for order in orders if order.status == "canceled"]
    candles = len(payload["chart"]["ohlcv"]) if isinstance(payload.get("chart"), dict) else None
    cards = [
        metric_card("Info", [("Bot", stats["bot"], "text"), ("Symbol", output.config.symbol, "text"), ("Window", f"{output.config.start} -> {output.config.end}", "text"), ("Duration", duration_label(output), "text"), ("Candles", candles, "int")]),
        metric_card("Statistics", [("Botruns", len(starts), "int"), ("Positions", len(positions), "int"), ("Orders", len(orders), "int"), ("Fills", int(stats["fills"]), "int"), ("Cancellations", len(canceled), "int")]),
        metric_card("Performance", [("Net Profit", net, "pnl"), ("Gross Profit", gross_profit, "pnl"), ("Gross Loss", gross_loss, "pnl"), ("Expected Value", ratio(net, len(closed)), "pnl"), ("Profit Factor", ratio(gross_profit, abs(gross_loss)), "num"), ("Sharpe Ratio", simple_sharpe(pnls), "num"), ("Recovery Factor", ratio(net, float(drawdown["max"] or 0)), "num")]),
        metric_card("Win/Loss", [("Win %", pct(len(wins), len(closed)), "good_pct"), ("Loss %", pct(len(losses), len(closed)), "bad_pct"), ("Wins", len(wins), "int"), ("Losses", len(losses), "int"), ("Flats", len(flats), "int"), ("Payoff Ratio", ratio(mean(wins) if wins else 0, abs(mean(losses)) if losses else 0), "num")]),
        metric_card("Wins", [("Wins", len(wins), "int"), ("Net Profit", gross_profit, "pnl"), ("Average Win Size", mean(wins) if wins else None, "pnl"), ("Largest Win Size", max(wins) if wins else None, "pnl"), ("Smallest Win Size", min(wins) if wins else None, "pnl"), ("Longest Win Streak", streak(pnls, True), "int")]),
        metric_card("Losses", [("Losses", len(losses), "int"), ("Net Loss", gross_loss, "pnl"), ("Average Loss Size", mean(losses) if losses else None, "pnl"), ("Largest Loss Size", min(losses) if losses else None, "pnl"), ("Smallest Loss Size", max(losses) if losses else None, "pnl"), ("Longest Loss Streak", streak(pnls, False), "int")]),
        metric_card("Long", side_summary(positions, "long")),
        metric_card("Short", side_summary(positions, "short")),
        metric_card("Drawdown", [("Max Drawdown", drawdown["max"], "risk"), ("Max DD %", drawdown["max_pct"], "risk_pct"), ("Total DD", drawdown["total"], "risk"), ("Average DD", drawdown["average"], "risk"), ("Longest DD Streak", drawdown["longest"], "int")]),
    ]
    return '<section class="summary-row">' + "".join(cards) + "</section>"


def config_table(output: RunOutput, toggle_target: str = "", plan: object | None = None) -> str:
    account = output.config.account
    plan = plan or output.plan
    risk, signaler, executor = report_labels(output)
    rows = [
        ("Name", output.config.name),
        ("Symbol", output.config.symbol),
        ("Window", f"{output.config.start} to {output.config.end}"),
        ("Risk", risk),
        ("Signaler", signaler),
        ("Executor", executor),
        ("Side", plan.side),
        ("Entry Price", fmt(output.config.grid.entry_price)),
        ("Lower Bound", fmt(plan.lower)),
        ("Upper Bound", fmt(plan.upper)),
        ("Levels", len(plan.levels)),
        ("Investment", fmt(output.config.grid.investment)),
        ("Reserve %", fmt(output.config.grid.reserve_pct)),
        ("Per Level Notional", fmt(plan.per_level_notional)),
        ("Maker Fee %", fmt(account.maker_fee_pct)),
        ("Taker Fee %", fmt(account.taker_fee_pct)),
        ("Slippage %", fmt(account.slippage_pct)),
        ("Leverage", fmt(account.leverage, 2)),
    ]
    body = "".join(f"<tr>{cell(key, cls='text')}{cell(value, cls='text')}</tr>" for key, value in rows)
    return sortable_table(f"{toggle_target}-table" if toggle_target else "configuration-table", "Configuration", [("Key", "text"), ("Value", "text")], body, toggle_target=toggle_target)


def cycle_pnl(side: str, qty: float, entry_price: float, exit_price: float, entry_liquidity: str, exit_liquidity: str, account) -> tuple[float, float]:
    if side == "long":
        entry_fill = account.fill_price("buy", entry_price)
        exit_fill = account.fill_price("sell", exit_price)
        gross = qty * (exit_fill - entry_fill)
    else:
        entry_fill = account.fill_price("sell", entry_price)
        exit_fill = account.fill_price("buy", exit_price)
        gross = qty * (entry_fill - exit_fill)
    fees = account.fee(qty * entry_fill, entry_liquidity) + account.fee(qty * exit_fill, exit_liquidity)
    return gross - fees, fees


def grid_level_table(output: RunOutput, toggle_target: str = "", plan: object | None = None) -> str:
    plan = plan or output.plan
    account = output.config.account
    rows = []
    top_index = len(plan.levels) - 1
    for index in reversed(range(len(plan.levels))):
        if index in {0, top_index}:
            rows.append(
                "<tr>"
                + cell(index, cls="center")
                + num_cell("na")
                + num_cell("na")
                + num_cell("na")
                + num_cell("na")
                + num_cell("na")
                + pnl_cell(None)
                + pnl_cell(None)
                + pnl_cell(None)
                + "</tr>"
            )
            continue
        if plan.side == "long":
            buy_price = plan.levels[index]
            sell_price = plan.levels[index + 1]
            qty = plan.per_level_notional / buy_price
            initial_pnl, _ = cycle_pnl("long", qty, output.config.grid.entry_price, sell_price, "taker", "maker", account)
            normal_pnl, fees = cycle_pnl("long", qty, buy_price, sell_price, "maker", "maker", account)
            boundary_pnl, _ = cycle_pnl("long", qty, buy_price, plan.lower, "maker", "taker", account)
        else:
            sell_price = plan.levels[index]
            buy_price = plan.levels[index - 1]
            qty = plan.per_level_notional / sell_price
            initial_pnl, _ = cycle_pnl("short", qty, output.config.grid.entry_price, buy_price, "taker", "maker", account)
            normal_pnl, fees = cycle_pnl("short", qty, sell_price, buy_price, "maker", "maker", account)
            boundary_pnl, _ = cycle_pnl("short", qty, sell_price, plan.upper, "maker", "taker", account)
        rows.append(
            "<tr>"
            + cell(index, cls="center")
            + num_cell(plan.per_level_notional)
            + num_cell(qty, 8)
            + num_cell(buy_price)
            + num_cell(sell_price)
            + num_cell(fees)
            + pnl_cell(initial_pnl)
            + pnl_cell(normal_pnl)
            + pnl_cell(boundary_pnl)
            + "</tr>"
        )
    return sortable_table(
        f"{toggle_target}-table" if toggle_target else "grid-levels-table",
        "Grid Levels",
        [
            ("Level", "center"),
            ("Allocated Investment", "num"),
            ("Sz", "num"),
            ("Buy Price", "num"),
            ("Sell Price", "num"),
            ("Fee", "num"),
            ("Initial PnL", "num"),
            ("Normal PnL", "num"),
            ("Boundary Loss", "num"),
        ],
        "".join(rows),
        toggle_target=toggle_target,
    )


def executor_starting_price(events: list[dict[str, object]]) -> object:
    start = next((event for event in events if event.get("kind") == "executor_start"), None)
    return start.get("entry") if start else "na"


def positions_table(output: RunOutput, toggle_target: str = "", ledger: object | None = None) -> str:
    ledger = ledger or output.ledger
    rows: list[str] = []
    for position in sorted(ledger.positions.values(), key=lambda item: item.position_id):
        target = f"position-{position.position_id}".replace(":", "-")
        orders = [order for order in ledger.orders if order.position_id == position.position_id]
        rows.append(
            "<tr>"
            + raw_cell(toggle_button(target), cls="chev")
            + cell(position.position_id, cls="text")
            + cell(position.side, cls="center")
            + cell(position.level, cls="center")
            + num_cell(position.qty, 8)
            + pnl_cell(position.realized_pnl)
            + cell(position.status, cls="center")
            + cell(position.opened_at or "", cls="num")
            + cell(position.closed_at or "", cls="num")
            + "</tr>"
        )
        rows.append(detail_row(target, 9, orders_table(ledger, orders, target)))
    return sortable_table(
        f"{toggle_target}-table" if toggle_target else "positions-table",
        "Positions",
        [("", "chev"), ("Position", "text"), ("Side", "center"), ("Level", "center"), ("Qty", "num"), ("Realized PnL", "num"), ("Status", "center"), ("Opened", "num"), ("Closed", "num")],
        "".join(rows),
        toggle_target=toggle_target,
    )


def orders_table(ledger: object, orders: list[object], prefix: str) -> str:
    rows: list[str] = []
    for order in orders:
        target = f"{prefix}-order-{order.order_id}"
        fills = [fill for fill in ledger.fills if fill.order_id == order.order_id]
        rows.append(
            "<tr>"
            + raw_cell(toggle_button(target) if fills else "", cls="chev")
            + cell(order.order_id, cls="num")
            + cell(order.role, cls="center")
            + cell(order.side, cls="center")
            + cell(order.order_type, cls="center")
            + cell(order.level, cls="center")
            + num_cell(order.qty, 8)
            + num_cell(order.price)
            + cell(order.status, cls="center")
            + "</tr>"
        )
        if fills:
            rows.append(detail_row(target, 9, fills_table(fills, target)))
    return sortable_table(
        f"{prefix}-orders",
        "Orders",
        [("", "chev"), ("Order", "num"), ("Role", "center"), ("Side", "center"), ("Type", "center"), ("Level", "center"), ("Qty", "num"), ("Price", "num"), ("Status", "center")],
        "".join(rows),
    )


def fills_table(fills: list[object], prefix: str) -> str:
    body = "".join(
        "<tr>"
        + cell(fill.fill_id, cls="num")
        + cell(fill.side, cls="center")
        + num_cell(fill.qty, 8)
        + num_cell(fill.price)
        + num_cell(fill.fee)
        + cell(fill.liquidity, cls="center")
        + cell(fill.ts, cls="num")
        + "</tr>"
        for fill in fills
    )
    return sortable_table(f"{prefix}-fills", "Fills", [("Fill", "num"), ("Side", "center"), ("Qty", "num"), ("Price", "num"), ("Fee", "num"), ("Liquidity", "center"), ("Timestamp", "num")], body)


def executor_sections(output: RunOutput, executor: object, index: int) -> str:
    return (
        config_table(output, f"executor-{index}-configuration", executor.plan)
        + grid_level_table(output, f"executor-{index}-grid-levels", executor.plan)
        + positions_table(output, f"executor-{index}-positions", executor.ledger)
    )


def executor_table(output: RunOutput, stats: dict[str, object]) -> str:
    risk, signaler, executor = report_labels(output)
    rows: list[str] = []
    for index, row in enumerate(output.executors(), start=1):
        target = f"executor-{index}"
        rows.append(
            "<tr>"
            + raw_cell(toggle_button(target), cls="chev")
            + cell(row.title, cls="text")
            + cell(risk, cls="center")
            + cell(signaler, cls="center")
            + cell(executor, cls="center")
            + cell(output.config.symbol, cls="center")
            + cell(f"{output.config.start} to {output.config.end}", cls="center")
            + num_cell(executor_starting_price(row.events))
            + cell(len(row.ledger.positions), cls="num")
            + pnl_cell(row.ledger.realized_pnl())
            + "</tr>"
            + detail_row(target, 10, executor_sections(output, row, index))
        )
    return sortable_table(
        "executors-table",
        "Executor Table",
        [("", "chev"), ("Executor", "text"), ("Risk", "center"), ("Signaler", "center"), ("Type", "center"), ("Symbol", "center"), ("Window", "center"), ("Starting Price", "num"), ("Positions", "num"), ("Net PnL", "num")],
        "".join(rows),
        "h2",
    )


def report_html(output: RunOutput, payload: dict[str, object]) -> str:
    stats = payload["stats"]
    title = report_title(str(payload["run_id"]), output)
    return f"""<!doctype html>
<html>
<head>
  <meta charset="utf-8">
  <title>{escape(title)}</title>
  <script src="https://cdn.jsdelivr.net/npm/echarts@6.0.0/dist/echarts.min.js"></script>
  <style>
    body {{ margin: 0; padding: 18px; background: #101318; color: #d1d5db; font: 300 13px "Segoe UI", Arial, sans-serif; }}
    h1 {{ margin: 0 0 12px; font-size: 22px; font-weight: 300; color: #f8fafc; }}
    h2 {{ margin: 0; font-size: 16px; font-weight: 300; color: #e5e7eb; }}
    h3 {{ margin: 0; font-size: 14px; font-weight: 300; color: #e5e7eb; }}
    .summary-row {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 8px; margin-bottom: 12px; }}
    .summary-card {{ background: #151a21; border: 1px solid #2b3440; border-radius: 6px; padding: 8px 9px; min-width: 0; }}
    .summary-title {{ color: #e5e7eb; font-size: 12px; font-weight: 400; margin-bottom: 7px; }}
    .metric-row {{ display: flex; justify-content: space-between; gap: 10px; line-height: 1.55; }}
    .metric-label {{ color: #8b96a8; font-size: 11px; }}
    .metric-value {{ color: #f8fafc; font-size: 11px; text-align: right; font-variant-numeric: tabular-nums; }}
    .positive {{ color: #22c55e; }}
    .negative {{ color: #ef4444; }}
    .na {{ color: #8b96a8; }}
    .chart-toolbar {{ display: flex; justify-content: space-between; gap: 12px; align-items: center; margin: 8px 0; }}
    #chart-readout {{ min-height: 22px; color: #cbd5e1; font-size: 12px; }}
    .legend {{ display: flex; gap: 10px; flex-wrap: wrap; justify-content: flex-end; font-size: 12px; color: #cbd5e1; }}
    .legend span {{ display: inline-flex; align-items: center; gap: 5px; white-space: nowrap; }}
    .swatch {{ width: 18px; height: 0; border-top: 2px dashed var(--color); }}
    .dot {{ width: 9px; height: 9px; border-radius: 999px; border: 2px solid var(--color); }}
    #chart {{ min-height: 1280px; }}
    .report-actions {{ display: flex; gap: 8px; margin: 16px 0 10px; }}
    .report-actions button, .toggle {{ border: 1px solid #384252; background: #151a21; color: #d1d5db; border-radius: 5px; padding: 4px 8px; cursor: pointer; font-weight: 300; }}
    .toggle {{ width: 28px; padding: 2px 0; }}
    .table-heading {{ display: flex; align-items: center; justify-content: space-between; gap: 12px; margin: 12px 0 6px; }}
    .table-heading h2, .table-heading h3 {{ display: inline-flex; align-items: center; gap: 8px; white-space: nowrap; }}
    .table-filter {{ width: min(360px, 40vw); margin-left: auto; padding: 6px 8px; color: #e5e7eb; background: #0b0f14; border: 1px solid #2b3440; border-radius: 5px; }}
    table {{ border-collapse: collapse; width: 100%; background: #151a21; margin-bottom: 10px; }}
    th, td {{ border-bottom: 1px solid #2b3440; padding: 6px 8px; text-align: center; vertical-align: top; }}
    th {{ color: #9ca3af; cursor: pointer; user-select: none; font-weight: 300; }}
    .text {{ text-align: left; }}
    .center, .chev {{ text-align: center; }}
    .num {{ text-align: right; font-variant-numeric: tabular-nums; }}
    .chev {{ width: 34px; }}
    .detail-row > td {{ background: #111820; padding: 10px 12px; }}
    .hidden {{ display: none; }}
  </style>
</head>
<body>
  <h1>{escape(title)}</h1>
  {summary_cards(output, stats, payload)}
  <div class="chart-toolbar">
    <div id="chart-readout"></div>
    <div class="legend">
      <span><i class="swatch" style="--color:#2dd4bf"></i> Grid</span>
      <span><i class="swatch" style="--color:#60a5fa"></i> Equity</span>
      <span><i class="swatch" style="--color:#64748b"></i> Volume</span>
      <span><i class="dot" style="--color:#e5e7eb"></i> Entry</span>
      <span><i class="dot" style="--color:#22c55e"></i> Exit profit</span>
      <span><i class="dot" style="--color:#ef4444"></i> Exit loss</span>
    </div>
  </div>
  <div id="chart"></div>
  <section class="report-actions">
    <button id="expand-all">Expand All</button>
    <button id="collapse-all">Collapse All</button>
  </section>
  {executor_table(output, stats)}
  <script>
{chart_script(payload)}
{report_script()}
  </script>
</body>
</html>
"""


def report_script() -> str:
    return """
document.querySelectorAll(".toggle").forEach((button) => {
  button.addEventListener("click", () => {
    const row = document.getElementById(button.dataset.target);
    if (!row) return;
    const hidden = row.classList.toggle("hidden");
    button.textContent = hidden ? ">" : "v";
  });
});

document.getElementById("expand-all").addEventListener("click", () => {
  document.querySelectorAll(".detail-row").forEach((row) => row.classList.remove("hidden"));
  document.querySelectorAll(".toggle").forEach((button) => button.textContent = "v");
});

document.getElementById("collapse-all").addEventListener("click", () => {
  document.querySelectorAll(".detail-row").forEach((row) => row.classList.add("hidden"));
  document.querySelectorAll(".toggle").forEach((button) => button.textContent = ">");
});

document.querySelectorAll(".table-filter").forEach((input) => {
  input.addEventListener("input", () => {
    const table = document.getElementById(input.dataset.table);
    const query = input.value.toLowerCase();
    if (!table) return;
    Array.from(table.tBodies[0].rows).forEach((row) => {
      if (row.classList.contains("detail-row")) {
        if (query) row.classList.add("hidden");
        return;
      }
      const match = row.textContent.toLowerCase().includes(query);
      row.style.display = match ? "" : "none";
      const next = row.nextElementSibling;
      if (next && next.classList.contains("detail-row") && (!match || query)) next.classList.add("hidden");
    });
  });
});

function rowGroups(table) {
  const rows = Array.from(table.tBodies[0].rows);
  const groups = [];
  for (let index = 0; index < rows.length; index += 1) {
    const row = rows[index];
    if (row.classList.contains("detail-row")) continue;
    const group = [row];
    const next = rows[index + 1];
    if (next && next.classList.contains("detail-row")) group.push(next);
    groups.push(group);
  }
  return groups;
}

function sortValue(row, index) {
  const text = (row.cells[index] ? row.cells[index].textContent : "").trim();
  const number = Number(text.replace(/,/g, ""));
  return Number.isFinite(number) && text !== "" ? number : text.toLowerCase();
}

document.querySelectorAll("th[data-sort]").forEach((header) => {
  header.addEventListener("click", () => {
    const table = header.closest("table");
    const index = Array.from(header.parentNode.children).indexOf(header);
    const direction = header.dataset.direction === "asc" ? "desc" : "asc";
    header.dataset.direction = direction;
    const groups = rowGroups(table).sort((left, right) => {
      const a = sortValue(left[0], index);
      const b = sortValue(right[0], index);
      if (a < b) return direction === "asc" ? -1 : 1;
      if (a > b) return direction === "asc" ? 1 : -1;
      return 0;
    });
    groups.forEach((group) => group.forEach((row) => table.tBodies[0].appendChild(row)));
  });
});
"""


def chart_script(payload: dict[str, object]) -> str:
    chart_json = json.dumps({"config": payload["config"], "chart": payload["chart"]}, separators=(",", ":"))
    return f"""
const payload = {chart_json};
const c = payload.chart;
const chartReadout = document.getElementById("chart-readout");

function fmtPrice(value) {{
  return Number(value).toLocaleString(undefined, {{ minimumFractionDigits: 2, maximumFractionDigits: 2 }});
}}

function fmtVolume(value) {{
  const number = Number(value);
  if (!Number.isFinite(number)) return "";
  if (Math.abs(number) >= 1e9) return `${{(number / 1e9).toFixed(2)}}B`;
  if (Math.abs(number) >= 1e6) return `${{(number / 1e6).toFixed(2)}}M`;
  if (Math.abs(number) >= 1e3) return `${{(number / 1e3).toFixed(2)}}K`;
  return number.toFixed(2);
}}

function chartIndex(params) {{
  const rows = Array.isArray(params) ? params : [params];
  const row = rows.find((item) => item && item.seriesType === "candlestick") || rows.find((item) => item && item.dataIndex != null);
  const index = row ? Number(row.dataIndex) : c.ohlcv.length - 1;
  return Number.isFinite(index) ? Math.max(0, Math.min(c.ohlcv.length - 1, index)) : c.ohlcv.length - 1;
}}

function chartAxisTime(value, index) {{
  const tick = chartAxisTick(value);
  if (!tick) return String(value || "");
  const previous = Number(index) > 0 ? chartAxisTick(c.categories[Number(index) - 1]) : null;
  const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  if (previous && tick.year !== previous.year) return tick.year;
  if (!previous || tick.month !== previous.month || tick.day === "01") return months[Number(tick.month) - 1];
  if (tick.date !== previous.date) return String(Number(tick.day));
  return tick.time;
}}

function chartAxisTick(value) {{
  const text = String(value || "");
  const parts = text.split(" ");
  if (parts.length !== 2) return null;
  const date = parts[0].split("-");
  if (date.length !== 3) return null;
  return {{ year: date[0], month: date[1], day: date[2], date: parts[0], time: parts[1] }};
}}

function chartUpdateReadout(index) {{
  const row = c.ohlcv[index];
  if (!row) return;
  const sideClass = Number(row.close) >= Number(row.open) ? "color:#22c55e" : "color:#ef4444";
  chartReadout.innerHTML = [
    `<strong>${{payload.config.general.symbol}}</strong>`,
    `<span>${{c.categories[index]}}</span>`,
    `<span>O ${{fmtPrice(row.open)}}</span>`,
    `<span>H ${{fmtPrice(row.high)}}</span>`,
    `<span>L ${{fmtPrice(row.low)}}</span>`,
    `<span style="${{sideClass}}">C ${{fmtPrice(row.close)}}</span>`,
    `<span>V ${{fmtVolume(row.volume)}}</span>`
  ].join(" &nbsp; ");
}}

function chartTooltip(params) {{
  const index = chartIndex(params);
  chartUpdateReadout(index);
  return c.categories[index] || "";
}}

function overlayStyle(name, kind) {{
  const styles = c.settings.overlays || {{}};
  const style = styles[name] || styles.default || {{}};
  return {{
    color: style.color || "#94a3b8",
    width: kind === "box" ? (style.boxWidth ?? 1.2) : (style.lineWidth ?? 0.9),
    opacity: kind === "box" ? (style.boxOpacity ?? 0.75) : (style.lineOpacity ?? 0.4),
    dash: styles.dash || "dashed"
  }};
}}

function markerStyle(item) {{
  const styles = {{
    signal_long: {{ color: c.settings.signals.longColor, symbol: "triangle", size: 13, rotate: 0 }},
    signal_short: {{ color: c.settings.signals.shortColor, symbol: "triangle", size: 13, rotate: 180 }},
    executor_long: {{ color: c.settings.signals.longColor, symbol: "diamond", size: 12, rotate: 0 }},
    executor_short: {{ color: c.settings.signals.shortColor, symbol: "diamond", size: 12, rotate: 0 }},
    entry: {{ color: c.settings.fills.entryColor, symbol: "circle", size: 9, rotate: 0 }},
    exit_profit: {{ color: c.settings.fills.exitProfitColor, symbol: "circle", size: 17, rotate: 0 }},
    exit_loss: {{ color: c.settings.fills.exitLossColor, symbol: "circle", size: 17, rotate: 0 }}
  }};
  return styles[item.style_name] || {{ color: "#94a3b8", symbol: "circle", size: 11, rotate: 0 }};
}}

function addCandles(series, panel, index) {{
  series.push({{
    name: panel.title,
    type: "candlestick",
    data: c.candles,
    xAxisIndex: index,
    yAxisIndex: index,
    itemStyle: {{
      color: c.settings.candles.upColor,
      color0: c.settings.candles.downColor,
      borderColor: c.settings.candles.upBorderColor,
      borderColor0: c.settings.candles.downBorderColor
    }},
    z: 3
  }});
}}

function addEquityLine(series, panel, index) {{
  const bot = c.bots[panel.bot] || {{}};
  const start = Number(payload.config.account && payload.config.account.starting_equity || 0);
  const equity = bot.equity || [];
  const last = Number(equity[equity.length - 1]);
  const color = Number.isFinite(last) && start && last < start ? c.settings.equity.belowColor : c.settings.equity.aboveColor;
  series.push({{
    name: `${{panel.title}} Equity`,
    type: "line",
    data: equity,
    xAxisIndex: index,
    yAxisIndex: index,
    showSymbol: false,
    step: c.settings.equity.step,
    lineStyle: {{ color, width: 1.8 }},
    itemStyle: {{ color }},
    markLine: start ? {{
      silent: true,
      symbol: "none",
      label: {{ show: false }},
      lineStyle: {{ color: c.settings.equity.baselineColor, width: 1 }},
      data: [{{ yAxis: start }}]
    }} : undefined,
    z: 4
  }});
}}

function volumeData() {{
  return c.ohlcv.map((row) => ({{
    value: row.volume,
    itemStyle: {{ color: Number(row.close) >= Number(row.open) ? c.settings.volume.upColor : c.settings.volume.downColor }}
  }}));
}}

function addVolumeBars(series, index) {{
  series.push({{
    name: "Volume",
    type: "bar",
    data: volumeData(),
    xAxisIndex: index,
    yAxisIndex: index,
    barWidth: "60%",
    silent: true,
    z: 2
  }});
}}

function addDashedLine(series, panelIndex, name, data, style, closeShape = false) {{
  const points = closeShape && data.length ? data.concat([data[0]]) : data;
  series.push({{
    name,
    type: "line",
    data: points,
    xAxisIndex: panelIndex,
    yAxisIndex: panelIndex,
    showSymbol: false,
    silent: true,
    lineStyle: {{ color: style.color, width: style.width, type: style.dash, opacity: style.opacity }},
    z: 7
  }});
}}

function addMarker(series, panelIndex, item) {{
  const style = markerStyle(item);
  series.push({{
    name: item.name,
    type: "scatter",
    data: item.data,
    symbol: style.symbol,
    symbolSize: style.size,
    symbolRotate: style.rotate || 0,
    xAxisIndex: panelIndex,
    yAxisIndex: panelIndex,
    itemStyle: style.symbol === "circle"
      ? {{ color: "rgba(0,0,0,0)", borderColor: style.color, borderWidth: 2.3 }}
      : {{ color: style.color }},
    z: 12
  }});
}}

function addItem(series, panelIndex, item) {{
  if (item.kind === "box") {{
    addDashedLine(series, panelIndex, item.name, item.points, overlayStyle(item.style_name || "default", "box"), true);
  }} else if (item.kind === "line") {{
    addDashedLine(series, panelIndex, item.name, item.data, overlayStyle(item.style_name || "default", "line"));
  }} else if (item.kind === "marker") {{
    addMarker(series, panelIndex, item);
  }}
}}

function axisBounds(values, padRatio = 0.04, minPad = 1) {{
  const nums = (values || []).map(Number).filter(Number.isFinite);
  if (!nums.length) return {{}};
  const low = Math.min(...nums);
  const high = Math.max(...nums);
  const pad = Math.max((high - low) * padRatio, minPad);
  return {{ min: low - pad, max: high + pad }};
}}

function chartCreate() {{
  const chartElement = document.getElementById("chart");
  const panels = c.panels || [];
  const priceHeight = 375;
  const equityHeight = 110;
  const volumeHeight = 120;
  const rowGap = 14;
  const groupGap = 34;
  const topPad = 30;
  const bottomPad = 70;
  const chartHeight = topPad + panels.length * (priceHeight + equityHeight + rowGap + groupGap) + volumeHeight + bottomPad;
  chartElement.style.height = `${{chartHeight}}px`;
  const chart = echarts.init(chartElement, undefined, {{ renderer: "canvas" }});
  const series = [];
  const grids = [];
  const xAxis = [];
  const yAxis = [];
  const graphics = [];
  let top = topPad;
  panels.forEach((panel, index) => {{
    const priceIndex = grids.length;
    grids.push({{ left: 54, right: 86, top, height: priceHeight }});
    xAxis.push({{
      type: "category",
      gridIndex: priceIndex,
      data: c.categories,
      axisLabel: {{ show: false, color: "#9ca3af", formatter: chartAxisTime }},
      axisTick: {{ show: false }}
    }});
    yAxis.push({{
      gridIndex: priceIndex,
      scale: true,
      position: "right",
      axisLabel: {{ color: "#9ca3af", formatter: fmtPrice }},
      splitLine: {{ show: false }}
    }});
    graphics.push({{ type: "text", left: 14, top: top + 6, style: {{ text: panel.title, fill: "#9ca3af", font: "12px Segoe UI" }} }});
    addCandles(series, panel, priceIndex);
    const bot = c.bots[panel.bot] || {{}};
    (bot.chart_display || []).forEach((item) => addItem(series, priceIndex, item));

    top += priceHeight + rowGap;
    const equityIndex = grids.length;
    grids.push({{ left: 54, right: 86, top, height: equityHeight }});
    xAxis.push({{
      type: "category",
      gridIndex: equityIndex,
      data: c.categories,
      axisLabel: {{ show: false, color: "#9ca3af", formatter: chartAxisTime }},
      axisTick: {{ show: false }}
    }});
    yAxis.push({{
      gridIndex: equityIndex,
      ...axisBounds(bot.equity || [], 0.05, 5),
      scale: true,
      position: "right",
      axisLabel: {{ color: "#9ca3af", formatter: fmtPrice }},
      splitLine: {{ show: false }}
    }});
    graphics.push({{ type: "text", left: 14, top: top + 6, style: {{ text: `${{panel.title}} equity`, fill: "#9ca3af", font: "12px Segoe UI" }} }});
    addEquityLine(series, panel, equityIndex);
    top += equityHeight + groupGap;
  }});
  const volumeIndex = grids.length;
  grids.push({{ left: 54, right: 86, top, height: volumeHeight }});
  xAxis.push({{
    type: "category",
    gridIndex: volumeIndex,
    data: c.categories,
    axisLabel: {{ show: true, color: "#9ca3af", formatter: chartAxisTime }},
    axisTick: {{ show: false }}
  }});
  yAxis.push({{
    gridIndex: volumeIndex,
    scale: true,
    position: "right",
    axisLabel: {{ color: "#9ca3af", formatter: fmtVolume }},
    splitLine: {{ show: false }}
  }});
  graphics.push({{ type: "text", left: 14, top: top + 6, style: {{ text: "Volume", fill: "#9ca3af", font: "12px Segoe UI" }} }});
  addVolumeBars(series, volumeIndex);
  const allAxisIndexes = xAxis.map((_, index) => index);
  chart.setOption({{
    backgroundColor: "transparent",
    animation: false,
    tooltip: {{ trigger: "axis", axisPointer: {{ type: "cross" }}, confine: true, formatter: chartTooltip }},
    legend: {{ show: false }},
    axisPointer: {{ link: [{{ xAxisIndex: "all" }}], label: {{ backgroundColor: "#374151" }} }},
    graphic: graphics,
    grid: grids,
    xAxis,
    yAxis,
    dataZoom: [
      {{ type: "inside", xAxisIndex: allAxisIndexes }},
      {{ type: "slider", xAxisIndex: allAxisIndexes, height: 22, bottom: 18 }}
    ],
    series
  }});
  chartUpdateReadout(c.ohlcv.length - 1);
  chart.on("updateAxisPointer", (event) => {{
    const info = event.axesInfo && event.axesInfo[0];
    if (info && info.value != null) chartUpdateReadout(chartIndex({{ dataIndex: info.value }}));
  }});
  window.addEventListener("resize", () => chart.resize());
}}

chartCreate();
"""
