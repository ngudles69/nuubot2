from __future__ import annotations

from datetime import UTC, datetime
from html import escape
import json
from pathlib import Path
import shutil
from statistics import mean, pstdev

from .account_series import account_series
from .chart import chart_display, chart_payload
from .chart_items import chart_time
from .config import executor_entry_price, executor_investment, require_grid_config, require_pbot_config, require_pyramidbot_config, require_tradebot_config
from .data import parse_date_us, parse_end_us
from .executor_registry import executor_family, runtime_executor_family
from .metrics import duration_seconds, net_profit_pct, rounded, simple_apr_pct
from .runner import ExecutorRuntime, RunOutput


def write_result(
    run_dir: Path,
    template_path: Path,
    output: RunOutput,
    command: list[str],
    timing_seconds: float,
    config_file: str = "config.toml",
) -> dict[str, object]:
    run_dir.mkdir(parents=True, exist_ok=True)
    run_id = run_dir.name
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
        "botruns": botrun_rows(output),
        "executors": executor_payload(output),
        "timing_seconds": round(timing_seconds, 6),
        "chart_display": chart_display(output),
        "chart": chart_payload(output),
        "signals": [signal_row(event) for event in output.signals],
        "signaler_rows": list(output.signaler_rows),
        "events": executor_event_rows(output),
    }
    (run_dir / json_file).write_text(json.dumps(payload, indent=2), encoding="utf-8")
    html = report_html(output, payload)
    (run_dir / report_file).write_text(html, encoding="utf-8")
    return {
        "run_dir": str(run_dir),
        "report_file": report_file,
        "json_file": json_file,
        "config_file": config_file,
        "db_file": db_file,
        "stats": stats,
        "executors": [
            {"name": row["name"], "title": row["title"], "stats": row["stats"]}
            for row in payload["executors"]
            if isinstance(row, dict)
        ],
        "timing_seconds": payload["timing_seconds"],
    }


def stats_row(output: RunOutput) -> dict[str, object]:
    positions, orders, fills = output_rows(output)
    botruns = botrun_rows(output)
    apr_seconds, apr_basis = apr_duration(output)
    return stats_from_rows(
        "combined",
        positions,
        orders,
        fills,
        botruns,
        output.config.account.starting_equity,
        combined_equity_values(output),
        apr_duration_seconds=apr_seconds,
        apr_basis=apr_basis,
    )


def signal_row(event: object) -> dict[str, object]:
    return {
        "kind": getattr(event, "kind", ""),
        "ts": int(getattr(event, "ts", 0)),
        "side": getattr(event, "side", ""),
        "signal_id": getattr(event, "signal_id", ""),
        "bid": float(getattr(event, "bid", 0.0)),
        "ask": float(getattr(event, "ask", 0.0)),
        "crossover_bar_ts": int(getattr(event, "crossover_bar_ts", 0)),
        "signal_bar_ts": int(getattr(event, "signal_bar_ts", 0)),
        "atr": float(getattr(event, "atr", 0.0)),
        "action": getattr(event, "action", ""),
        "payload": getattr(event, "payload", {}),
    }


def executor_payload(output: RunOutput) -> list[dict[str, object]]:
    return [
        {
            "name": executor.name,
            "title": executor.title,
            "stats": executor_stats(output, executor),
            "botruns": lifecycle_botruns(executor, executor_investment(output.config)),
        }
        for executor in output.executors()
    ]


def executor_event_rows(output: RunOutput) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for executor in output.executors():
        rows.extend({"executor": executor.name, "executor_title": executor.title, **dict(row)} for row in executor.events)
    return rows


def executor_stats(output: RunOutput, executor: ExecutorRuntime) -> dict[str, object]:
    positions, orders, fills = executor_rows(executor)
    botruns = lifecycle_botruns(executor, executor_investment(output.config))
    apr_seconds, apr_basis = apr_duration(output)
    return stats_from_rows(
        executor.title,
        positions,
        orders,
        fills,
        botruns,
        output.config.account.starting_equity,
        executor_equity_values(output, executor),
        apr_duration_seconds=apr_seconds,
        apr_basis=apr_basis,
    )


def output_rows(output: RunOutput) -> tuple[list[object], list[object], list[object]]:
    positions: list[object] = []
    orders: list[object] = []
    fills: list[object] = []
    for executor in output.executors():
        executor_positions, executor_orders, executor_fills = executor_rows(executor)
        positions.extend(executor_positions)
        orders.extend(executor_orders)
        fills.extend(executor_fills)
    return positions, orders, fills


def executor_rows(executor: ExecutorRuntime) -> tuple[list[object], list[object], list[object]]:
    positions = sorted(executor.ledger.positions.values(), key=lambda item: (item.closed_at or item.opened_at or 0, item.position_id))
    return positions, list(executor.ledger.orders), list(executor.ledger.fills)


def botrun_rows(output: RunOutput) -> list[dict[str, object]]:
    return [row for executor in output.executors() for row in lifecycle_botruns(executor, executor_investment(output.config))]


def lifecycle_botruns(executor: ExecutorRuntime, investment: float = 0.0) -> list[dict[str, object]]:
    positions, orders, fills = executor_rows(executor)
    starts = [row for row in sorted(executor.events, key=lambda row: int(row.get("ts") or 0)) if row.get("kind") == "executor_start"]
    stops = [row for row in sorted(executor.events, key=lambda row: int(row.get("ts") or 0)) if row.get("kind") == "executor_stop"]
    rows: list[dict[str, object]] = []
    stop_index = 0
    for index, start in enumerate(starts, start=1):
        start_ts = int(start.get("ts") or 0)
        while stop_index < len(stops) and int(stops[stop_index].get("ts") or 0) < start_ts:
            stop_index += 1
        stop = stops[stop_index] if stop_index < len(stops) else None
        if stop:
            stop_index += 1
        stop_ts = int(stop.get("ts") or 0) if stop else max((fill.ts for fill in fills), default=start_ts)
        run_positions = [position for position in positions if start_ts <= int(position.opened_at or 0) <= stop_ts]
        run_fills = [fill for fill in fills if start_ts <= int(fill.ts) <= stop_ts]
        position_ids = {position.position_id for position in run_positions}
        fill_order_ids = {fill.order_id for fill in run_fills}
        run_orders = [order for order in orders if order.position_id in position_ids or order.order_id in fill_order_ids]
        pnl = sum(position.realized_pnl for position in run_positions if position.status == "closed")
        fees = sum(fill.fee for fill in run_fills)
        seconds = duration_seconds(start_ts, stop_ts)
        pct = net_profit_pct(pnl, investment)
        rows.append(
            {
                "executor": executor.title,
                "bot": executor.name,
                "botrun_id": f"{executor.name}-botrun-{index}",
                "side": str(start.get("side") or ""),
                "reason": str((stop or {}).get("reason") or ""),
                "ts_start": start_ts,
                "ts_stop": stop_ts,
                "duration_seconds": round(seconds, 3),
                "investment": round(investment, 8),
                "pnl": round(pnl, 8),
                "net_profit_pct": rounded(pct),
                "apr_pct": rounded(simple_apr_pct(pct, seconds)),
                "fees": round(fees, 8),
                "positions": len(run_positions),
                "orders": len(run_orders),
                "fills": len(run_fills),
            }
        )
    return rows


def stats_from_rows(
    bot: str,
    positions: list[object],
    orders: list[object],
    fills: list[object],
    botruns: list[dict[str, object]],
    starting_equity: float,
    equity_values: list[float] | None = None,
    apr_duration_seconds: float | None = None,
    apr_basis: str = "botrun",
) -> dict[str, object]:
    closed = [position for position in positions if position.status == "closed"]
    pnls = [float(row["pnl"]) for row in botruns]
    wins = [value for value in pnls if value > 0]
    losses = [value for value in pnls if value < 0]
    flats = [value for value in pnls if value == 0]
    net = sum(pnls)
    net_pct = net_profit_pct(net, starting_equity)
    active_seconds = botruns_duration_seconds(botruns)
    seconds = float(apr_duration_seconds) if apr_duration_seconds is not None else active_seconds
    basis = apr_basis if apr_duration_seconds is not None else "botrun"
    fees = sum(fill.fee for fill in fills)
    botrun_drawdown = drawdown_stats(pnls, starting_equity)
    drawdown = equity_drawdown_stats(equity_values or [], starting_equity) if equity_values else botrun_drawdown
    long_stats = side_stats(botruns, "long")
    short_stats = side_stats(botruns, "short")
    return {
        "bot": bot,
        "duration_seconds": round(seconds, 3),
        "active_duration_seconds": round(active_seconds, 3),
        "apr_basis": basis,
        "botruns": len(botruns),
        "positions": len(positions),
        "closed_positions": len(closed),
        "orders": len(orders),
        "fills": len(fills),
        "canceled_orders": len([order for order in orders if order.status == "canceled"]),
        "wins": len(wins),
        "losses": len(losses),
        "flats": len(flats),
        "win_pct": pct(len(wins), len(botruns)),
        "loss_pct": pct(len(losses), len(botruns)),
        "net_pnl": round(net, 8),
        "net_profit_pct": rounded(net_pct),
        "apr_pct": rounded(simple_apr_pct(net_pct, seconds)),
        "gross_profit": round(sum(wins), 8),
        "gross_loss": round(sum(losses), 8),
        "expected_value": round(mean(pnls), 8) if pnls else None,
        "profit_factor": ratio(sum(wins), abs(sum(losses))),
        "payoff_ratio": ratio(mean(wins) if wins else 0, abs(mean(losses)) if losses else 0),
        "sharpe_ratio": simple_sharpe(pnls),
        "average_win_size": mean(wins) if wins else None,
        "largest_win_size": max(wins) if wins else None,
        "smallest_win_size": min(wins) if wins else None,
        "longest_win_streak": streak(pnls, True),
        "average_loss_size": mean(losses) if losses else None,
        "largest_loss_size": min(losses) if losses else None,
        "smallest_loss_size": max(losses) if losses else None,
        "longest_loss_streak": streak(pnls, False),
        "max_drawdown_source": "equity_series" if equity_values else "botrun_sequence",
        "max_drawdown": rounded(drawdown["max"]),
        "max_drawdown_pct": rounded(drawdown["max_pct"]),
        "total_drawdown": rounded(drawdown["total"]),
        "average_drawdown": rounded(drawdown["average"]),
        "longest_drawdown": drawdown["longest"],
        "recovery_factor": ratio(net, float(drawdown["max"] or 0)),
        "botrun_max_drawdown": rounded(botrun_drawdown["max"]),
        "botrun_max_drawdown_pct": rounded(botrun_drawdown["max_pct"]),
        "fees": round(fees, 8),
        "ending_equity": round(starting_equity + net, 8),
        **{f"long_{key}": value for key, value in long_stats.items()},
        **{f"short_{key}": value for key, value in short_stats.items()},
    }


def side_stats(botruns: list[dict[str, object]], side: str) -> dict[str, object]:
    selected = [row for row in botruns if row.get("side") == side]
    pnls = [float(row["pnl"]) for row in selected]
    wins = [value for value in pnls if value > 0]
    losses = [value for value in pnls if value < 0]
    drawdown = drawdown_stats(pnls, 0.0) if selected else {"max": None}
    return {
        "botruns": len(selected),
        "win_pct": pct(len(wins), len(selected)),
        "net_pnl": round(sum(pnls), 8) if selected else None,
        "average_profit": mean(pnls) if pnls else None,
        "max_dd": rounded(drawdown["max"]),
        "profit_factor": ratio(sum(wins), abs(sum(losses))),
        "sharpe_ratio": simple_sharpe(pnls),
    }


def combined_equity_values(output: RunOutput) -> list[float]:
    rows = equity_quote_rows(output)
    if not rows:
        return []
    starting = output.config.account.starting_equity
    executor_values = [account_series(rows, starting, executor.ledger)["equity"] for executor in output.executors()]
    if not executor_values:
        return []
    return [
        round(starting + sum(values[index] - starting for values in executor_values), 8)
        for index in range(len(rows))
    ]


def executor_equity_values(output: RunOutput, executor: ExecutorRuntime) -> list[float]:
    rows = equity_quote_rows(output)
    if not rows:
        return []
    return account_series(rows, output.config.account.starting_equity, executor.ledger)["equity"]


def equity_quote_rows(output: RunOutput) -> list[dict[str, object]]:
    rows = []
    for quote in sorted((event for event in output.config.events if event.kind == "quote"), key=lambda event: event.ts):
        rows.append({"ts": quote.ts, "bid": quote.bid, "ask": quote.ask, "close": round((quote.bid + quote.ask) / 2, 8)})
    return rows


def apr_duration(output: RunOutput) -> tuple[float | None, str]:
    seconds = window_duration_seconds(output)
    return (seconds, "window") if seconds is not None else (None, "botrun")


def window_duration_seconds(output: RunOutput) -> float | None:
    try:
        start_us = parse_date_us(output.config.start)
        end_us = parse_end_us(output.config.end)
    except ValueError:
        return None
    seconds = (end_us - start_us) / 1_000_000
    return seconds if seconds > 0 else None


def botruns_duration_seconds(botruns: list[dict[str, object]]) -> float:
    if not botruns:
        return 0.0
    intervals = sorted(
        (int(row["ts_start"]), int(row["ts_stop"]))
        for row in botruns
        if int(row["ts_stop"]) > int(row["ts_start"])
    )
    if not intervals:
        return 0.0
    merged: list[list[int]] = []
    for start, stop in intervals:
        if not merged or start > merged[-1][1]:
            merged.append([start, stop])
        else:
            merged[-1][1] = max(merged[-1][1], stop)
    return sum(duration_seconds(start, stop) for start, stop in merged)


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
    window_seconds = window_duration_seconds(output)
    if window_seconds is not None:
        seconds = max(0, int(window_seconds))
    else:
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
    if kind == "profit_pct":
        return f'<span class="{sign_class(value)}">{escape(fmt_pct(value))}</span>'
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


def pct_cell(value: object) -> str:
    return raw_cell(metric_value(value, "profit_pct"), cls="num")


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
    drawdown_pcts: list[float] = []
    longest = current = 0
    for value in values:
        equity += value
        peak = max(peak, equity)
        drawdown = peak - equity
        if drawdown > 0:
            current += 1
            drawdowns.append(drawdown)
            drawdown_pcts.append(pct(drawdown, peak) or 0.0)
        else:
            current = 0
        longest = max(longest, current)
    max_drawdown = max(drawdowns) if drawdowns else 0.0
    return {
        "max": max_drawdown,
        "max_pct": max(drawdown_pcts) if drawdown_pcts else 0.0,
        "total": sum(drawdowns),
        "average": mean(drawdowns) if drawdowns else 0.0,
        "longest": longest,
    }


def equity_drawdown_stats(values: list[float], starting_equity: float) -> dict[str, object]:
    if not values:
        return {"max": None, "max_pct": None, "total": None, "average": None, "longest": None}
    peak = starting_equity
    drawdowns: list[float] = []
    drawdown_pcts: list[float] = []
    longest = current = 0
    for equity in values:
        peak = max(peak, equity)
        drawdown = peak - equity
        if drawdown > 0:
            current += 1
            drawdowns.append(drawdown)
            drawdown_pcts.append(pct(drawdown, peak) or 0.0)
        else:
            current = 0
        longest = max(longest, current)
    return {
        "max": max(drawdowns) if drawdowns else 0.0,
        "max_pct": max(drawdown_pcts) if drawdown_pcts else 0.0,
        "total": sum(drawdowns),
        "average": mean(drawdowns) if drawdowns else 0.0,
        "longest": longest,
    }


def side_summary(botruns: list[dict[str, object]], side: str) -> list[tuple[str, object, str]]:
    selected = [row for row in botruns if row.get("side") == side]
    pnls = [float(row["pnl"]) for row in selected]
    wins = [value for value in pnls if value > 0]
    losses = [value for value in pnls if value < 0]
    if not selected:
        return [(f"{side.title()}s", 0, "int"), ("Win %", None, "good_pct"), ("Net Profit", None, "pnl"), ("Average Profit", None, "pnl"), ("Max DD", None, "risk"), ("Profit Factor", None, "num"), ("Sharpe Ratio", None, "num")]
    drawdown = drawdown_stats(pnls, 0.0)
    return [
        (f"{side.title()}s", len(selected), "int"),
        ("Win %", pct(len(wins), len(selected)), "good_pct"),
        ("Net Profit", sum(pnls), "pnl"),
        ("Average Profit", mean(pnls) if pnls else None, "pnl"),
        ("Max DD", drawdown["max"], "risk"),
        ("Profit Factor", ratio(sum(wins), abs(sum(losses))), "num"),
        ("Sharpe Ratio", simple_sharpe(pnls), "num"),
    ]


def summary_cards(output: RunOutput, stats: dict[str, object], payload: dict[str, object]) -> str:
    positions, orders, fills = output_rows(output)
    return summary_cards_for(output, stats, botrun_rows(output), positions, orders, fills, payload)


def executor_summary_cards(output: RunOutput, executor: ExecutorRuntime, payload: dict[str, object]) -> str:
    positions, orders, fills = executor_rows(executor)
    return summary_cards_for(output, executor_stats(output, executor), lifecycle_botruns(executor), positions, orders, fills, payload)


def summary_section(title: str, cards: str) -> str:
    return f'<h2 class="summary-heading">{escape(title)}</h2>{cards}'


def executor_summary_sections(output: RunOutput, payload: dict[str, object]) -> str:
    return "".join(summary_section(f"{executor.title} Summary", executor_summary_cards(output, executor, payload)) for executor in output.executors())


BOTRUN_REVIEW_FIELDS = [
    ("analysis_status", "Analysis Status"),
    ("failure_category", "Failure Category"),
    ("failure_subcategory", "Failure Subcategory"),
    ("failure_reason", "Failure Reason"),
    ("failure_description", "Failure Description"),
    ("wrong_assumption", "Wrong Assumption"),
    ("failure_tags_json", "Failure Tags"),
    ("what_could_be_done", "What Could Be Done"),
    ("suggested_action", "Suggested Action"),
    ("review_confidence", "Review Confidence"),
    ("reviewed_at", "Reviewed At"),
    ("reviewed_by", "Reviewed By"),
]


def botrun_review_table(payload: dict[str, object]) -> str:
    annotation = payload.get("botrun_annotation")
    if not isinstance(annotation, dict):
        return ""
    body = "".join(
        "<tr>"
        + cell(label, cls="text")
        + cell(botrun_review_value(annotation.get(key)), cls="text")
        + "</tr>"
        for key, label in BOTRUN_REVIEW_FIELDS
    )
    return sortable_table(
        "botrun-review-table",
        "Botrun Review",
        [("Field", "text"), ("Value", "text")],
        body,
        "h2",
    )


def botrun_review_value(value: object) -> object:
    return "" if value is None else value


def summary_cards_for(output: RunOutput, stats: dict[str, object], botruns: list[dict[str, object]], positions: list[object], orders: list[object], fills: list[object], payload: dict[str, object]) -> str:
    pnls = [float(row["pnl"]) for row in botruns]
    wins = [value for value in pnls if value > 0]
    losses = [value for value in pnls if value < 0]
    flats = [value for value in pnls if value == 0]
    gross_profit = sum(wins)
    gross_loss = sum(losses)
    net = float(stats["net_pnl"])
    starting_equity = output.config.account.starting_equity
    drawdown = {
        "max": stats.get("max_drawdown"),
        "max_pct": stats.get("max_drawdown_pct"),
        "total": stats.get("total_drawdown"),
        "average": stats.get("average_drawdown"),
        "longest": stats.get("longest_drawdown"),
    }
    canceled = [order for order in orders if order.status == "canceled"]
    candles = len(payload["chart"]["ohlcv"]) if isinstance(payload.get("chart"), dict) else None
    cards = [
        metric_card("Info", [("Bot", stats["bot"], "text"), ("Symbol", output.config.symbol, "text"), ("Window", f"{output.config.start} -> {output.config.end}", "text"), ("Duration", duration_label(output), "text"), ("Candles", candles, "int")]),
        metric_card("Statistics", [("Botruns", int(stats["botruns"]), "int"), ("Positions", len(positions), "int"), ("Orders", len(orders), "int"), ("Fills", len(fills), "int"), ("Cancellations", len(canceled), "int")]),
        metric_card("Performance", [("Net Profit", net, "pnl"), ("Net Profit %", stats["net_profit_pct"], "profit_pct"), ("APR %", stats["apr_pct"], "profit_pct"), ("Gross Profit", gross_profit, "pnl"), ("Gross Loss", gross_loss, "pnl"), ("Expected Value", stats["expected_value"], "pnl"), ("Profit Factor", stats["profit_factor"], "num"), ("Sharpe Ratio", simple_sharpe(pnls), "num"), ("Recovery Factor", ratio(net, float(drawdown["max"] or 0)), "num")]),
        metric_card("Win/Loss", [("Win %", pct(len(wins), len(botruns)), "good_pct"), ("Loss %", pct(len(losses), len(botruns)), "bad_pct"), ("Wins", len(wins), "int"), ("Losses", len(losses), "int"), ("Flats", len(flats), "int"), ("APR %", stats["apr_pct"], "profit_pct"), ("Payoff Ratio", stats["payoff_ratio"], "num")]),
        metric_card("Wins", [("Wins", len(wins), "int"), ("Net Profit", gross_profit, "pnl"), ("Average Win Size", mean(wins) if wins else None, "pnl"), ("Largest Win Size", max(wins) if wins else None, "pnl"), ("Smallest Win Size", min(wins) if wins else None, "pnl"), ("Longest Win Streak", streak(pnls, True), "int")]),
        metric_card("Losses", [("Losses", len(losses), "int"), ("Net Loss", gross_loss, "pnl"), ("Average Loss Size", mean(losses) if losses else None, "pnl"), ("Largest Loss Size", min(losses) if losses else None, "pnl"), ("Smallest Loss Size", max(losses) if losses else None, "pnl"), ("Longest Loss Streak", streak(pnls, False), "int")]),
        metric_card("Long", side_summary(botruns, "long")),
        metric_card("Short", side_summary(botruns, "short")),
        metric_card("Drawdown", [("Max Drawdown", drawdown["max"], "risk"), ("Max DD %", drawdown["max_pct"], "risk_pct"), ("Total DD", drawdown["total"], "risk"), ("Average DD", drawdown["average"], "risk"), ("Longest DD Streak", drawdown["longest"], "int")]),
    ]
    return '<section class="summary-row">' + "".join(cards) + "</section>"


def config_table(output: RunOutput, toggle_target: str = "", plan: object | None = None) -> str:
    account = output.config.account
    plan = plan or output.plan
    risk, signaler, executor = report_labels(output)
    rows = common_config_rows(output, plan, risk, signaler, executor)
    family = executor_family(str(output.config.raw["executor"]["executor_kind"]))
    if family == "pbot":
        cfg = require_pbot_config(output.config)
        rows.extend(
            [
                ("Entry Price", fmt(cfg.entry_price)),
                ("Initial Stop %", fmt(cfg.stop_loss_pct)),
                ("Risk %", fmt(cfg.risk_pct)),
                ("Investment", fmt(cfg.investment)),
                ("Add R Multiples", ", ".join(fmt(value) for value in cfg.add_r_multiples)),
                ("Add Size Multipliers", ", ".join(fmt(value) for value in cfg.add_size_multipliers)),
                ("Trail R Multiple", fmt(cfg.trail_r_multiple)),
            ]
        )
    elif family == "pyramidbot":
        cfg = require_pyramidbot_config(output.config)
        rows.extend(
            [
                ("Entry Price", fmt(cfg.entry_price)),
                ("Investment", fmt(cfg.investment)),
                ("Risk %", fmt(cfg.risk_pct)),
                ("ATR Multiple", fmt(cfg.atr_multiple)),
                ("Add R Multiples", ", ".join(fmt(value) for value in cfg.add_r_multiples)),
                ("Add Size Multipliers", ", ".join(fmt(value) for value in cfg.add_size_multipliers)),
                ("Lock R Multiple", fmt(cfg.lock_r_multiple)),
                ("Trail R Multiple", fmt(cfg.trail_r_multiple)),
                ("Required Payload Paths", ", ".join(cfg.required_payload_paths) if cfg.required_payload_paths else "none"),
            ]
        )
    elif family == "tradebot":
        cfg = require_tradebot_config(output.config)
        raw_kind = str(output.config.raw["executor"]["executor_kind"])
        fixed_target = raw_kind != "trailing-tradebot"
        rows.extend(
            [
                ("Entry Price", fmt(cfg.entry_price)),
                ("Investment", fmt(cfg.investment)),
                ("Risk %", fmt(cfg.risk_pct)),
                ("ATR Multiple", fmt(cfg.atr_multiple)),
                ("Reward R Multiple", fmt(cfg.reward_r_multiple) if fixed_target else "na"),
                ("Stop R Multiple", fmt(cfg.stop_r_multiple)),
                ("Trail Stop", str(True if raw_kind == "trailing-tradebot" else cfg.trail_stop).lower()),
                ("Trail R Multiple", fmt(1 if raw_kind == "trailing-tradebot" else cfg.trail_r_multiple)),
            ]
        )
    else:
        grid = require_grid_config(output.config)
        rows.extend(
            [
                ("Entry Price", fmt(grid.entry_price)),
                ("Lower Bound", fmt(plan.lower)),
                ("Upper Bound", fmt(plan.upper)),
                ("Levels", len(plan.levels)),
                ("Investment", fmt(grid.investment)),
                ("Signal Direction %", fmt(grid.sigdir_pct)),
                ("Opposite Direction %", fmt(grid.oppdir_pct)),
                ("Reserve %", fmt(grid.reserve_pct)),
                ("Per Level Notional", fmt(plan.per_level_notional)),
            ]
        )
        if grid.sigdir_atr_multiple > 0 or grid.oppdir_atr_multiple > 0:
            rows.extend(
                [
                    ("Signal Direction ATR Multiple", fmt(grid.sigdir_atr_multiple)),
                    ("Opposite Direction ATR Multiple", fmt(grid.oppdir_atr_multiple)),
                ]
            )
    rows.extend(
        [
            ("Maker Fee %", fmt(account.maker_fee_pct)),
            ("Taker Fee %", fmt(account.taker_fee_pct)),
            ("Slippage %", fmt(account.slippage_pct)),
            ("Leverage", fmt(account.leverage, 2)),
        ]
    )
    body = "".join(f"<tr>{cell(key, cls='text')}{cell(value, cls='text')}</tr>" for key, value in rows)
    return sortable_table(f"{toggle_target}-table" if toggle_target else "configuration-table", "Configuration", [("Key", "text"), ("Value", "text")], body, toggle_target=toggle_target)


def common_config_rows(output: RunOutput, plan: object, risk: str, signaler: str, executor: str) -> list[tuple[str, object]]:
    return [
        ("Name", output.config.name),
        ("Symbol", output.config.symbol),
        ("Window", f"{output.config.start} to {output.config.end}"),
        ("Risk", risk),
        ("Signaler", signaler),
        ("Executor", executor),
        ("Side", getattr(plan, "side", "")),
    ]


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
    grid = require_grid_config(output.config)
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
            initial_pnl, _ = cycle_pnl("long", qty, grid.entry_price, sell_price, "taker", "maker", account)
            normal_pnl, fees = cycle_pnl("long", qty, buy_price, sell_price, "maker", "maker", account)
            boundary_pnl, _ = cycle_pnl("long", qty, buy_price, plan.lower, "maker", "taker", account)
        else:
            sell_price = plan.levels[index]
            buy_price = plan.levels[index - 1]
            qty = plan.per_level_notional / sell_price
            initial_pnl, _ = cycle_pnl("short", qty, grid.entry_price, buy_price, "taker", "maker", account)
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


def pbot_level_table(output: RunOutput, toggle_target: str = "", plan: object | None = None) -> str:
    plan = plan or output.plan
    cfg = require_pbot_config(output.config)
    rows = []
    entry = executor_entry_price(output.config)
    one_r = entry * cfg.stop_loss_pct / 100
    stop = entry - one_r if getattr(plan, "side", cfg.side) == "long" else entry + one_r
    rows.append(
        "<tr>"
        + cell("Initial Stop", cls="text")
        + num_cell(stop)
        + cell("Pre-add invalidation", cls="text")
        + "</tr>"
    )
    for index, multiple in enumerate(cfg.add_r_multiples, start=1):
        price = entry + one_r * multiple if getattr(plan, "side", cfg.side) == "long" else entry - one_r * multiple
        rows.append(
            "<tr>"
            + cell(f"Add {index}", cls="text")
            + num_cell(price)
            + cell(f"{fmt(multiple)}R trigger, size {fmt(cfg.add_size_multipliers[index - 1])}x initial", cls="text")
            + "</tr>"
        )
    return sortable_table(
        f"{toggle_target}-table" if toggle_target else "pbot-levels-table",
        "Pbot Levels",
        [("Level", "text"), ("Price", "num"), ("Rule", "text")],
        "".join(rows),
        toggle_target=toggle_target,
    )


def tradebot_level_table(output: RunOutput, toggle_target: str = "", plan: object | None = None) -> str:
    cfg = require_tradebot_config(output.config)
    raw_kind = str(output.config.raw["executor"]["executor_kind"])
    rows = [
        "<tr>"
        + cell("Stop", cls="text")
        + cell(f"{fmt(cfg.stop_r_multiple)}R", cls="text")
        + cell("Exit loss", cls="text")
        + "</tr>",
    ]
    if raw_kind == "trailing-tradebot":
        rows.append(
            "<tr>"
            + cell("Trailing Stop", cls="text")
            + cell("1R", cls="text")
            + cell("Exit when the trailing stop is reached", cls="text")
            + "</tr>"
        )
    else:
        rows.append(
            "<tr>"
            + cell("Target", cls="text")
            + cell(f"{fmt(cfg.reward_r_multiple)}R", cls="text")
            + cell("Exit profit", cls="text")
            + "</tr>"
        )
    return sortable_table(
        f"{toggle_target}-table" if toggle_target else "tradebot-levels-table",
        "Tradebot Levels",
        [("Level", "text"), ("Distance", "text"), ("Rule", "text")],
        "".join(rows),
        toggle_target=toggle_target,
    )


def pyramidbot_level_table(output: RunOutput, toggle_target: str = "", plan: object | None = None) -> str:
    plan = plan or output.plan
    cfg = require_pyramidbot_config(output.config)
    rows = []
    entry = executor_entry_price(output.config)
    one_r = entry * cfg.atr_multiple
    stop = entry - one_r if getattr(plan, "side", cfg.side) == "long" else entry + one_r
    rows.append(
        "<tr>"
        + cell("Initial Stop", cls="text")
        + cell(f"{fmt(cfg.atr_multiple)} ATR", cls="text")
        + num_cell(stop)
        + cell("Pre-add invalidation", cls="text")
        + "</tr>"
    )
    for index, multiple in enumerate(cfg.add_r_multiples, start=1):
        price = entry + one_r * multiple if getattr(plan, "side", cfg.side) == "long" else entry - one_r * multiple
        rows.append(
            "<tr>"
            + cell(f"Add {index}", cls="text")
            + cell(f"{fmt(multiple)}R", cls="text")
            + num_cell(price)
            + cell(f"Size {fmt(cfg.add_size_multipliers[index - 1])}x initial; stop locks {fmt(cfg.lock_r_multiple)}R plus trailing rule", cls="text")
            + "</tr>"
        )
    return sortable_table(
        f"{toggle_target}-table" if toggle_target else "pyramidbot-levels-table",
        "Pyramidbot Levels",
        [("Level", "text"), ("Distance", "text"), ("Modeled Price", "num"), ("Rule", "text")],
        "".join(rows),
        toggle_target=toggle_target,
    )


def executor_starting_price(events: list[dict[str, object]]) -> object:
    start = next((event for event in events if event.get("kind") == "executor_start"), None)
    return start.get("entry") if start else "na"


def executor_time(events: list[dict[str, object]], kind: str) -> str:
    event = next((row for row in events if row.get("kind") == kind), None)
    return chart_time(int(event["ts"])) if event and event.get("ts") is not None else "na"


def botruns_table(executor: ExecutorRuntime, investment: float, toggle_target: str = "") -> str:
    body = "".join(
        "<tr>"
        + cell(row["botrun_id"], cls="text")
        + cell(row["side"], cls="center")
        + cell(chart_time(int(row["ts_start"])), cls="text")
        + cell(chart_time(int(row["ts_stop"])), cls="text")
        + cell(row["reason"], cls="center")
        + pnl_cell(row["pnl"])
        + pct_cell(row["net_profit_pct"])
        + pct_cell(row["apr_pct"])
        + num_cell(row["fees"])
        + cell(row["positions"], cls="num")
        + cell(row["orders"], cls="num")
        + cell(row["fills"], cls="num")
        + "</tr>"
        for row in lifecycle_botruns(executor, investment)
    )
    return sortable_table(
        f"{toggle_target}-table" if toggle_target else "botruns-table",
        "Botruns",
        [("Botrun", "text"), ("Side", "center"), ("Start", "text"), ("Stop", "text"), ("Reason", "center"), ("PnL", "num"), ("Net Profit %", "num"), ("APR %", "num"), ("Fees", "num"), ("Positions", "num"), ("Orders", "num"), ("Fills", "num")],
        body,
        toggle_target=toggle_target,
    )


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
            + cell(getattr(position, "trade_failure_reason", ""), cls="text")
            + "</tr>"
        )
        rows.append(detail_row(target, 10, orders_table(ledger, orders, target)))
    return sortable_table(
        f"{toggle_target}-table" if toggle_target else "positions-table",
        "Positions",
        [("", "chev"), ("Position", "text"), ("Side", "center"), ("Level", "center"), ("Qty", "num"), ("Realized PnL", "num"), ("Status", "center"), ("Opened", "num"), ("Closed", "num"), ("Failure Reason", "text")],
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
    family = runtime_executor_family(str(output.config.raw["executor"]["executor_kind"]), str(executor.name))
    if family == "pbot":
        level_table = pbot_level_table
    elif family == "pyramidbot":
        level_table = pyramidbot_level_table
    elif family == "tradebot":
        level_table = tradebot_level_table
    else:
        level_table = grid_level_table
    return (
        botruns_table(executor, executor_investment(output.config), f"executor-{index}-botruns")
        + config_table(output, f"executor-{index}-configuration", executor.plan)
        + level_table(output, f"executor-{index}-levels", executor.plan)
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
            + cell(executor_time(row.events, "executor_start"), cls="text")
            + cell(executor_time(row.events, "executor_stop"), cls="text")
            + cell(len(lifecycle_botruns(row)), cls="num")
            + num_cell(executor_starting_price(row.events))
            + cell(len(row.ledger.positions), cls="num")
            + pnl_cell(row.ledger.realized_pnl())
            + "</tr>"
            + detail_row(target, 13, executor_sections(output, row, index))
        )
    return sortable_table(
        "executors-table",
        "Executor Table",
        [("", "chev"), ("Executor", "text"), ("Risk", "center"), ("Signaler", "center"), ("Type", "center"), ("Symbol", "center"), ("Window", "center"), ("Start", "text"), ("Stop", "text"), ("Botruns", "num"), ("Starting Price", "num"), ("Positions", "num"), ("Net PnL", "num")],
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
    .summary-heading {{ margin: 14px 0 8px; }}
    .summary-card {{ background: #151a21; border: 1px solid #2b3440; border-radius: 6px; padding: 8px 9px; min-width: 0; }}
    .summary-title {{ color: #e5e7eb; font-size: 12px; font-weight: 400; margin-bottom: 7px; }}
    .metric-row {{ display: flex; justify-content: space-between; gap: 10px; line-height: 1.55; }}
    .metric-label {{ color: #8b96a8; font-size: 11px; }}
    .metric-value {{ color: #f8fafc; font-size: 11px; text-align: right; font-variant-numeric: tabular-nums; }}
    .positive {{ color: #22c55e; }}
    .negative {{ color: #ef4444; }}
    .na {{ color: #8b96a8; }}
    .chart-toolbar {{ display: flex; justify-content: space-between; gap: 12px; align-items: center; margin: 8px 0; }}
    .chart-tabs {{ display: inline-flex; gap: 4px; margin: 6px 0 2px; }}
    .chart-tabs button {{ border: 1px solid #384252; background: #151a21; color: #d1d5db; border-radius: 5px; padding: 4px 10px; cursor: pointer; font-weight: 300; }}
    .chart-tabs button.active {{ background: #26303d; color: #f8fafc; }}
    #chart-readout {{ min-height: 22px; color: #cbd5e1; font-size: 12px; }}
    .legend {{ display: flex; gap: 10px; flex-wrap: wrap; justify-content: flex-end; font-size: 12px; color: #cbd5e1; }}
    .legend span {{ display: inline-flex; align-items: center; gap: 5px; white-space: nowrap; }}
    .swatch {{ width: 18px; height: 0; border-top: 2px dashed var(--color); }}
    .dot {{ width: 9px; height: 9px; border-radius: 999px; border: 2px solid var(--color); }}
    .xmark {{ color: var(--color); font-size: 12px; font-weight: 500; font-style: normal; line-height: 1; }}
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
  {summary_section("Overall Summary", summary_cards(output, stats, payload))}
  {executor_summary_sections(output, payload)}
  {botrun_review_table(payload)}
  <div id="chart-tabs" class="chart-tabs"></div>
  <div class="chart-toolbar">
    <div id="chart-readout"></div>
    <div class="legend">
      <span><i class="swatch" style="--color:#22c55e"></i> Grid profit</span>
      <span><i class="swatch" style="--color:#ef4444"></i> Grid loss</span>
      <span><i class="swatch" style="--color:#f59e0b"></i> EMA fast</span>
      <span><i class="swatch" style="--color:#06b6d4"></i> EMA slow</span>
      <span><i class="xmark" style="--color:#22c55e">X</i> Bull cross</span>
      <span><i class="xmark" style="--color:#ef4444">X</i> Bear cross</span>
      <span><i class="swatch" style="--color:#0000ff"></i> Balance</span>
      <span><i class="swatch" style="--color:#008000"></i> Equity</span>
      <span>(Net Profit%) [APR %]</span>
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
const chartRoot = payload.chart;
let activeTimeframe = chartRoot.default_timeframe || "1h";
let c = chartData(activeTimeframe);
let chartInstance = null;
const chartReadout = document.getElementById("chart-readout");
const chartTabs = document.getElementById("chart-tabs");

function chartData(timeframe) {{
  const view = chartRoot.views && chartRoot.views[timeframe] ? chartRoot.views[timeframe] : chartRoot;
  return {{ ...view, settings: chartRoot.settings || view.settings || {{}} }};
}}

function setActiveTab() {{
  chartTabs.querySelectorAll("button").forEach((button) => {{
    button.classList.toggle("active", button.dataset.timeframe === activeTimeframe);
  }});
}}

function chartSetupTabs() {{
  const timeframes = chartRoot.timeframes || [{{ id: activeTimeframe, label: activeTimeframe }}];
  chartTabs.innerHTML = timeframes.map((row) => (
    `<button type="button" data-timeframe="${{row.id}}">${{row.label}}</button>`
  )).join("");
  chartTabs.querySelectorAll("button").forEach((button) => {{
    button.addEventListener("click", () => {{
      activeTimeframe = button.dataset.timeframe;
      c = chartData(activeTimeframe);
      setActiveTab();
      chartCreate();
    }});
  }});
  setActiveTab();
}}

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

function lineStyle(name) {{
  const indicators = c.settings.indicators || {{}};
  const indicatorStyles = {{
    ema_fast: indicators.ema9Color || "#f59e0b",
    ema_slow: indicators.ema21Color || "#06b6d4"
  }};
  if (indicatorStyles[name]) {{
    return {{ color: indicatorStyles[name], width: 1.4, opacity: 1, dash: "solid" }};
  }}
  return overlayStyle(name || "default", "line");
}}

function markerStyle(item) {{
  const xSymbol = "path://M-6,-4L-4,-6L0,-2L4,-6L6,-4L2,0L6,4L4,6L0,2L-4,6L-6,4L-2,0Z";
  const styles = {{
    bull_cross: {{ color: c.settings.signals.longColor, symbol: xSymbol, size: 13, rotate: 0 }},
    bear_cross: {{ color: c.settings.signals.shortColor, symbol: xSymbol, size: 13, rotate: 0 }},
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

function addAccountLine(series, panel, index, name, data, color, step, markStart = false) {{
  const start = Number(payload.config.account && payload.config.account.starting_equity || 0);
  series.push({{
    name: `${{panel.title}} ${{name}}`,
    type: "line",
    data,
    xAxisIndex: index,
    yAxisIndex: index,
    showSymbol: false,
    step,
    lineStyle: {{ color, width: name === "Balance" ? 1.5 : 1.8 }},
    itemStyle: {{ color }},
    markLine: markStart && start ? {{
      silent: true,
      symbol: "none",
      label: {{ show: false }},
      lineStyle: {{ color: c.settings.equity.baselineColor, width: 1 }},
      data: [{{ yAxis: start }}]
    }} : undefined,
    z: name === "Equity" ? 5 : 4
  }});
}}

function addEquityLines(series, panel, index) {{
  const bot = c.bots[panel.bot] || {{}};
  addAccountLine(series, panel, index, "Balance", bot.balance || [], c.settings.equity.balanceColor, c.settings.equity.balanceStep, true);
  addAccountLine(series, panel, index, "Equity", bot.equity || [], c.settings.equity.equityColor, false);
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

function addLabel(series, panelIndex, item) {{
  series.push({{
    name: item.name,
    type: "scatter",
    data: item.data.map((row) => ({{
      ...row,
      value: row.value,
      label: {{
        show: true,
        formatter: (params) => {{
          const data = params.data || {{}};
          return data.prefix && data.pnl_text && data.pnl_class
            ? `{{meta|${{data.prefix}} }}{{${{data.pnl_class}}|${{data.pnl_text}} ${{data.net_profit_text || ""}} ${{data.apr_text || ""}}}}`
            : (data.text || "");
        }},
        position: "right",
        offset: [2, -4],
        align: "left",
        verticalAlign: "bottom",
        color: "#9ca3af",
        fontSize: 12,
        fontWeight: 500,
        textBorderColor: "#101318",
        textBorderWidth: 3,
        rich: {{
          meta: {{ color: "#9ca3af", fontSize: 12, fontWeight: 500, textBorderColor: "#101318", textBorderWidth: 3 }},
          positive: {{ color: "#22c55e", fontSize: 12, fontWeight: 500, textBorderColor: "#101318", textBorderWidth: 3 }},
          negative: {{ color: "#ef4444", fontSize: 12, fontWeight: 500, textBorderColor: "#101318", textBorderWidth: 3 }}
        }}
      }}
    }})),
    symbolSize: 0,
    xAxisIndex: panelIndex,
    yAxisIndex: panelIndex,
    silent: true,
    z: 13
  }});
}}

function addItem(series, panelIndex, item) {{
  if (item.kind === "box") {{
    addDashedLine(series, panelIndex, item.name, item.points, overlayStyle(item.style_name || "default", "box"), true);
  }} else if (item.kind === "line") {{
    addDashedLine(series, panelIndex, item.name, item.data, lineStyle(item.style_name || "default"));
  }} else if (item.kind === "marker") {{
    addMarker(series, panelIndex, item);
  }} else if (item.kind === "label") {{
    addLabel(series, panelIndex, item);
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
  if (chartInstance) chartInstance.dispose();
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
  chartInstance = chart;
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
      ...axisBounds([...(bot.balance || []), ...(bot.equity || [])], 0.05, 5),
      scale: true,
      position: "right",
      axisLabel: {{ color: "#9ca3af", formatter: fmtPrice }},
      splitLine: {{ show: false }}
    }});
    graphics.push({{ type: "text", left: 14, top: top + 6, style: {{ text: `${{panel.title}} equity`, fill: "#9ca3af", font: "12px Segoe UI" }} }});
    addEquityLines(series, panel, equityIndex);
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
}}

chartSetupTabs();
chartCreate();
window.addEventListener("resize", () => {{
  if (chartInstance) chartInstance.resize();
}});
"""
