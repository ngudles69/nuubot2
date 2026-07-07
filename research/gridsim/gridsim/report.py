from __future__ import annotations

from datetime import UTC, datetime
from html import escape
import json
from pathlib import Path
import shutil

from gridsim.chart import chart_display, chart_payload
from gridsim.runner import RunOutput


def write_result(run_dir: Path, template_path: Path, output: RunOutput, command: list[str], timing_seconds: float) -> dict[str, object]:
    run_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(template_path, run_dir / "config.toml")
    write_jsonl(run_dir / "orders.jsonl", [order.to_row() for order in output.ledger.orders])
    write_jsonl(run_dir / "fills.jsonl", [fill.to_row() for fill in output.ledger.fills])
    write_jsonl(run_dir / "positions.jsonl", [position.to_row() for position in output.ledger.positions.values()])
    stats = stats_row(output)
    report_file = f"report_{run_dir.name}.html"
    payload: dict[str, object] = {
        "schema": 1,
        "created_at": datetime.now(UTC).isoformat(),
        "command": command,
        "run_id": run_dir.name,
        "report_file": report_file,
        "config": output.config.raw,
        "stats": stats,
        "timing_seconds": round(timing_seconds, 6),
        "chart_display": chart_display(output),
        "chart": chart_payload(output),
        "events": output.events,
    }
    (run_dir / "result.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    html = report_html(output, payload)
    (run_dir / report_file).write_text(html, encoding="utf-8")
    return {"run_dir": str(run_dir), "report_file": report_file, "stats": stats, "timing_seconds": payload["timing_seconds"]}


def write_jsonl(path: Path, rows: list[dict[str, object]]) -> None:
    path.write_text("".join(json.dumps(row, separators=(",", ":")) + "\n" for row in rows), encoding="utf-8")


def stats_row(output: RunOutput) -> dict[str, object]:
    positions = list(output.ledger.positions.values())
    closed = [position for position in positions if position.status == "closed"]
    wins = [position for position in closed if position.realized_pnl > 0]
    losses = [position for position in closed if position.realized_pnl < 0]
    net = output.ledger.realized_pnl()
    fees = sum(fill.fee for fill in output.ledger.fills)
    return {
        "bot": "gridbot",
        "positions": len(positions),
        "closed_positions": len(closed),
        "orders": len(output.ledger.orders),
        "fills": len(output.ledger.fills),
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


def fmt(value: object, digits: int = 4) -> str:
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return f"{value:,.{digits}f}"
    return str(value)


def table_filter(table_id: str) -> str:
    return f'<input class="table-filter" data-table="{escape(table_id)}" placeholder="Filter table">'


def cell(value: object, tag: str = "td", attrs: str = "") -> str:
    return f"<{tag}{attrs}>{escape(str(value))}</{tag}>"


def raw_cell(value: str, tag: str = "td", attrs: str = "") -> str:
    return f"<{tag}{attrs}>{value}</{tag}>"


def sortable_table(table_id: str, headers: list[str], body: str) -> str:
    head = "".join(cell("", "th") if not header else cell(header, "th", ' data-sort="1"') for header in headers)
    return f'{table_filter(table_id)}<table id="{escape(table_id)}" class="report-table"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'


def toggle_button(target: str) -> str:
    return f'<button class="toggle" data-target="{escape(target)}" aria-label="Toggle row">&gt;</button>'


def detail_row(target: str, colspan: int, content: str) -> str:
    return f'<tr id="{escape(target)}" class="detail-row hidden"><td colspan="{colspan}">{content}</td></tr>'


def summary_cards(output: RunOutput, stats: dict[str, object]) -> str:
    items = [
        ("Net PnL", stats["net_pnl"]),
        ("Ending Equity", stats["ending_equity"]),
        ("Positions", stats["positions"]),
        ("Orders", stats["orders"]),
        ("Fills", stats["fills"]),
        ("Wins / Losses", f'{stats["wins"]} / {stats["losses"]}'),
        ("Fees", stats["fees"]),
        ("Duration", duration_label(output)),
    ]
    return '<section class="summary-row">' + "".join(
        f'<div class="summary-card"><span>{escape(name)}</span><strong>{escape(str(value))}</strong></div>' for name, value in items
    ) + "</section>"


def config_table(output: RunOutput) -> str:
    account = output.config.account
    plan = output.plan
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
        ("Per Level Notional", fmt(plan.per_level_notional)),
        ("Maker Fee %", fmt(account.maker_fee_pct)),
        ("Taker Fee %", fmt(account.taker_fee_pct)),
        ("Slippage %", fmt(account.slippage_pct)),
        ("Leverage", fmt(account.leverage, 2)),
    ]
    body = "".join(f"<tr>{cell(key)}{cell(value)}</tr>" for key, value in rows)
    return sortable_table("configuration-table", ["Key", "Value"], body)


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


def grid_level_table(output: RunOutput) -> str:
    plan = output.plan
    account = output.config.account
    rows = []
    for index in reversed(range(1, len(plan.levels) - 1)):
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
            + cell(index)
            + cell(fmt(buy_price))
            + cell(fmt(sell_price))
            + cell(fmt(fees, 6))
            + cell(fmt(initial_pnl, 6))
            + cell(fmt(normal_pnl, 6))
            + cell(fmt(boundary_pnl, 6))
            + "</tr>"
        )
    return sortable_table("grid-levels-table", ["Level", "Buy Price", "Sell Price", "Fee", "Initial PnL", "Normal PnL", "Boundary Loss"], "".join(rows))


def positions_table(output: RunOutput) -> str:
    rows: list[str] = []
    for position in sorted(output.ledger.positions.values(), key=lambda item: item.position_id):
        target = f"position-{position.position_id}".replace(":", "-")
        orders = [order for order in output.ledger.orders if order.position_id == position.position_id]
        rows.append(
            "<tr>"
            + raw_cell(toggle_button(target))
            + cell(position.position_id)
            + cell(position.side)
            + cell(position.level)
            + cell(fmt(position.qty, 8))
            + cell(fmt(position.realized_pnl, 6))
            + cell(position.status)
            + cell(position.opened_at or "")
            + cell(position.closed_at or "")
            + "</tr>"
        )
        rows.append(detail_row(target, 9, "<h3>Orders</h3>" + orders_table(output, orders, target)))
    return sortable_table("positions-table", ["", "Position", "Side", "Level", "Qty", "Realized PnL", "Status", "Opened", "Closed"], "".join(rows))


def orders_table(output: RunOutput, orders: list[object], prefix: str) -> str:
    rows: list[str] = []
    for order in orders:
        target = f"{prefix}-order-{order.order_id}"
        fills = [fill for fill in output.ledger.fills if fill.order_id == order.order_id]
        rows.append(
            "<tr>"
            + raw_cell(toggle_button(target) if fills else "")
            + cell(order.order_id)
            + cell(order.role)
            + cell(order.side)
            + cell(order.order_type)
            + cell(order.level)
            + cell(fmt(order.qty, 8))
            + cell(fmt(order.price))
            + cell(order.status)
            + "</tr>"
        )
        if fills:
            rows.append(detail_row(target, 9, "<h3>Fills</h3>" + fills_table(fills, target)))
    return sortable_table(f"{prefix}-orders", ["", "Order", "Role", "Side", "Type", "Level", "Qty", "Price", "Status"], "".join(rows))


def fills_table(fills: list[object], prefix: str) -> str:
    body = "".join(
        "<tr>"
        + cell(fill.fill_id)
        + cell(fill.side)
        + cell(fmt(fill.qty, 8))
        + cell(fmt(fill.price))
        + cell(fmt(fill.fee, 6))
        + cell(fill.liquidity)
        + cell(fill.ts)
        + "</tr>"
        for fill in fills
    )
    return sortable_table(f"{prefix}-fills", ["Fill", "Side", "Qty", "Price", "Fee", "Liquidity", "Timestamp"], body)


def executor_sections(output: RunOutput) -> str:
    sections = [
        ("Configuration", config_table(output)),
        ("Grid Levels", grid_level_table(output)),
        ("Positions", positions_table(output)),
    ]
    body = ""
    for index, (name, content) in enumerate(sections, start=1):
        target = f"executor-1-section-{index}"
        body += f"<tr>{raw_cell(toggle_button(target))}{cell(name)}</tr>"
        body += detail_row(target, 2, content)
    return sortable_table("executor-sections-table", ["", "Section"], body)


def executor_table(output: RunOutput, stats: dict[str, object]) -> str:
    target = "executor-1"
    risk, signaler, executor = report_labels(output)
    body = (
        "<tr>"
        + raw_cell(toggle_button(target))
        + cell("Executor 1")
        + cell(risk)
        + cell(signaler)
        + cell(executor)
        + cell(output.config.symbol)
        + cell(f"{output.config.start} to {output.config.end}")
        + cell(stats["positions"])
        + cell(stats["net_pnl"])
        + "</tr>"
        + detail_row(target, 9, executor_sections(output))
    )
    return sortable_table("executors-table", ["", "Executor", "Risk", "Signaler", "Type", "Symbol", "Window", "Positions", "Net PnL"], body)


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
    body {{ margin: 0; padding: 18px; background: #101418; color: #d1d5db; font: 300 13px "Segoe UI", Arial, sans-serif; }}
    h1 {{ margin: 0 0 12px; font-size: 22px; font-weight: 300; color: #f8fafc; }}
    h2 {{ margin: 18px 0 8px; font-size: 16px; font-weight: 300; color: #e5e7eb; }}
    h3 {{ margin: 12px 0 8px; font-size: 14px; font-weight: 300; color: #e5e7eb; }}
    .summary-row {{ display: grid; grid-template-columns: repeat(8, minmax(105px, 1fr)); gap: 8px; margin-bottom: 14px; }}
    .summary-card {{ background: #151a21; border: 1px solid #2b3440; border-radius: 6px; padding: 8px 9px; min-width: 0; }}
    .summary-card span {{ display: block; color: #8b96a8; font-size: 11px; }}
    .summary-card strong {{ display: block; margin-top: 4px; color: #f8fafc; font-size: 15px; font-weight: 400; overflow-wrap: anywhere; }}
    .chart-toolbar {{ display: flex; justify-content: space-between; gap: 12px; align-items: center; margin: 8px 0; }}
    #chart-readout {{ min-height: 22px; color: #cbd5e1; font-size: 12px; }}
    .legend {{ display: flex; gap: 10px; flex-wrap: wrap; justify-content: flex-end; font-size: 12px; color: #cbd5e1; }}
    .legend span {{ display: inline-flex; align-items: center; gap: 5px; white-space: nowrap; }}
    .swatch {{ width: 18px; height: 0; border-top: 2px dashed var(--color); }}
    .dot {{ width: 9px; height: 9px; border-radius: 999px; border: 2px solid var(--color); }}
    #chart {{ height: 740px; background: #0b0f14; border: 1px solid #2b3440; border-radius: 8px; }}
    .report-actions {{ display: flex; gap: 8px; margin: 16px 0 10px; }}
    .report-actions button, .toggle {{ border: 1px solid #384252; background: #151a21; color: #d1d5db; border-radius: 5px; padding: 4px 8px; cursor: pointer; font-weight: 300; }}
    .toggle {{ width: 28px; padding: 2px 0; }}
    .table-filter {{ width: min(360px, 100%); margin: 8px 0 6px; padding: 6px 8px; color: #e5e7eb; background: #0b0f14; border: 1px solid #2b3440; border-radius: 5px; }}
    table {{ border-collapse: collapse; width: 100%; background: #151a21; margin-bottom: 10px; }}
    th, td {{ border-bottom: 1px solid #2b3440; padding: 6px 8px; text-align: right; vertical-align: top; }}
    th {{ color: #9ca3af; text-align: left; cursor: pointer; user-select: none; }}
    th:first-child, td:first-child {{ width: 34px; text-align: center; }}
    th:nth-child(2), td:nth-child(2) {{ text-align: left; }}
    .detail-row > td {{ background: #111820; padding: 10px 12px; }}
    .hidden {{ display: none; }}
  </style>
</head>
<body>
  <h1>{escape(title)}</h1>
  <h2>Summary</h2>
  {summary_cards(output, stats)}
  <h2>Chart</h2>
  <div class="chart-toolbar">
    <div id="chart-readout"></div>
    <div class="legend">
      <span><i class="swatch" style="--color:#2dd4bf"></i> Grid</span>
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
  <h2>Executor Table</h2>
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

function chartAxisTime(value) {{
  return String(value || "");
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

function chartCreate() {{
  const chart = echarts.init(document.getElementById("chart"), undefined, {{ renderer: "canvas" }});
  const panels = c.panels || [];
  const series = [];
  const grids = [];
  const xAxis = [];
  const yAxis = [];
  const graphics = [];
  panels.forEach((panel, index) => {{
    const top = 30 + index * 310;
    grids.push({{ left: 54, right: 86, top, height: 250 }});
    xAxis.push({{
      type: "category",
      gridIndex: index,
      data: c.categories,
      axisLabel: {{ show: index === panels.length - 1, color: "#9ca3af", formatter: chartAxisTime }},
      axisTick: {{ show: false }}
    }});
    yAxis.push({{
      gridIndex: index,
      min: c.price_axis && c.price_axis.min,
      max: c.price_axis && c.price_axis.max,
      position: "right",
      axisLabel: {{ color: "#9ca3af", formatter: fmtPrice }},
      splitLine: {{ show: false }}
    }});
    graphics.push({{ type: "text", left: 14, top: top + 6, style: {{ text: panel.title, fill: "#9ca3af", font: "12px Segoe UI" }} }});
    addCandles(series, panel, index);
    const bot = c.bots[panel.bot] || {{}};
    (bot.chart_display || []).forEach((item) => addItem(series, index, item));
  }});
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
      {{ type: "inside", xAxisIndex: panels.map((_, index) => index) }},
      {{ type: "slider", xAxisIndex: panels.map((_, index) => index), height: 22, bottom: 18 }}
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
