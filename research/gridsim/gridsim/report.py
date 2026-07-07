from __future__ import annotations

from dataclasses import asdict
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
    payload: dict[str, object] = {
        "schema": 1,
        "created_at": datetime.now(UTC).isoformat(),
        "command": command,
        "config": output.config.raw,
        "stats": stats,
        "timing_seconds": round(timing_seconds, 6),
        "chart_display": chart_display(output),
        "chart": chart_payload(output),
        "events": output.events,
    }
    (run_dir / "result.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    html = report_html(output, payload)
    (run_dir / "report.html").write_text(html, encoding="utf-8")
    (run_dir / "report_gridbot.html").write_text(html, encoding="utf-8")
    return {"run_dir": str(run_dir), "stats": stats, "timing_seconds": payload["timing_seconds"]}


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


def report_html(output: RunOutput, payload: dict[str, object]) -> str:
    stats = payload["stats"]
    rows = "".join(f"<tr><th>{escape(str(key))}</th><td>{escape(str(value))}</td></tr>" for key, value in stats.items())
    fills = "".join(
        f"<tr><td>{fill.ts}</td><td>{escape(fill.side)}</td><td>{fill.qty:.8f}</td><td>{fill.price:.4f}</td><td>{fill.fee:.6f}</td></tr>"
        for fill in output.ledger.fills
    )
    return f"""<!doctype html>
<html>
<head>
  <meta charset="utf-8">
  <title>gridsim report</title>
  <script src="https://cdn.jsdelivr.net/npm/echarts@6.0.0/dist/echarts.min.js"></script>
  <style>
    body {{ margin: 0; padding: 18px; background: #101418; color: #d1d5db; font: 14px Arial, sans-serif; }}
    h1 {{ margin: 0 0 12px; font-size: 20px; }}
    h2 {{ margin: 18px 0 8px; font-size: 15px; color: #e5e7eb; }}
    .summary {{ display: grid; grid-template-columns: repeat(4, minmax(130px, 1fr)); gap: 10px; margin-bottom: 12px; }}
    .metric {{ background: #151a21; border: 1px solid #2b3440; border-radius: 8px; padding: 9px 10px; }}
    .metric span {{ display: block; color: #8b96a8; font-size: 12px; }}
    .metric strong {{ display: block; margin-top: 4px; color: #f8fafc; font-size: 18px; }}
    .chart-toolbar {{ display: flex; justify-content: space-between; gap: 12px; align-items: center; margin: 8px 0; }}
    #chart-readout {{ min-height: 22px; color: #cbd5e1; font-size: 12px; }}
    .legend {{ display: flex; gap: 10px; flex-wrap: wrap; justify-content: flex-end; font-size: 12px; color: #cbd5e1; }}
    .legend span {{ display: inline-flex; align-items: center; gap: 5px; white-space: nowrap; }}
    .swatch {{ width: 18px; height: 0; border-top: 2px dashed var(--color); }}
    .dot {{ width: 9px; height: 9px; border-radius: 999px; border: 2px solid var(--color); }}
    #chart {{ height: 740px; background: #0b0f14; border: 1px solid #2b3440; border-radius: 8px; }}
    table {{ border-collapse: collapse; width: 100%; background: #151a21; }}
    th, td {{ border-bottom: 1px solid #2b3440; padding: 6px 8px; text-align: right; }}
    th {{ color: #9ca3af; text-align: left; }}
    th:first-child, td:first-child {{ text-align: left; }}
  </style>
</head>
<body>
  <h1>{escape(output.config.name)}</h1>
  <div class="summary">
    <div class="metric"><span>Net PnL</span><strong>{escape(str(stats["net_pnl"]))}</strong></div>
    <div class="metric"><span>Ending Equity</span><strong>{escape(str(stats["ending_equity"]))}</strong></div>
    <div class="metric"><span>Fills</span><strong>{escape(str(stats["fills"]))}</strong></div>
    <div class="metric"><span>Fees</span><strong>{escape(str(stats["fees"]))}</strong></div>
  </div>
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
  <h2>Stats</h2>
  <table>{rows}</table>
  <h2>Fills</h2>
  <table><tr><th>ts</th><th>side</th><th>qty</th><th>price</th><th>fee</th></tr>{fills}</table>
  <script>
{chart_script(payload)}
  </script>
</body>
</html>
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
