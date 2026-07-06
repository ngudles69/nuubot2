# GUI Options

## Rule

Do not build a full GUI first.

First GUI milestone:

- one ECharts result page for completed backtests/sweepruns.
- dense tables for runs, bots, positions, orders, fills, and config.
- no fake data.

Build more GUI only after the simple executor and grid hedge executor produce
real persisted evidence.

## Options

### Black101081 Nautilus Web Interface

Status: best community starting point to audit.

Why:

- Nautilus-focused.
- FastAPI backend and React frontend.
- Claims strategy, order, position, risk, market data, backtest, and performance
  views.
- MIT licensed.

Risk:

- Must audit whether it is real Nautilus integration or mostly demo/admin UI.
- May not match our ECharts and sweep/bot data model.

Use:

- possible starting point for a thin Nautilus operator GUI.
- source of route, layout, and integration ideas.

### Local `nuubot` WebGUI

Status: strongest known reference for our sweep/result charts.

Why:

- already shows sweep list/detail pages.
- already renders ECharts candlesticks, volume, indicators, signal markers,
  entry/exit markers, balance/equity, and nested bot/position/order/fill
  tables.
- matches our sweep/sweeprun vocabulary.

Use:

- preferred reference for the first ECharts result page.
- likely easier to reuse concepts from here than from generic dashboards.

### `nuutrader2-web`

Status: more complete older frontend reference.

Use:

- ECharts chart kit ideas.
- historical chart grouping.
- grid/hedge overlays.
- indicator and marker overlays.
- sortable/drilldown result tables.

### Auxobots

Status: Nautilus grid-bot dashboard reference.

Why:

- Nautilus-powered grid bot.
- Django dashboard.
- live/testnet grid trading workflow.

Risk:

- Binance-focused.
- Not our Hyperliquid grid hedge model.

Use:

- grid dashboard and operator workflow reference.
- not a direct base unless audit proves it is small and reusable.

### NTP

Status: Nautilus platform reference.

Why:

- Nautilus platform with persistence, alerting, research tooling, validation,
  and Grafana monitoring.

Use:

- persistence/monitoring/research reference if we get stuck.
- not a GUI starting point.

### OctoBot Grid Bot

Status: feature reference only.

Why:

- grid mode supports per-pair grid config, buy/sell grids, trailing the grid,
  limited funds, per-order amount, fund dispatch, opposite-order delay, custom
  start price, and pause mirroring.
- useful operator feature checklist for our grid hedge bot.

Risk:

- not Nautilus.
- not our two-account Hyperliquid hedge model.

Use:

- reference feature list for grid behavior.
- do not use as the primary codebase.

## Excluded

### Hummingbot Dashboard

Status: exclude as a reusable GUI option.

Reason:

- too locked into Hummingbot. Consider it only if Hummingbot itself becomes the
  selected engine.

## Sources

- https://github.com/Black101081/Nautilus-Web-Interface
- https://github.com/aulekator/auxobots
- https://github.com/oakwoodgates/NTP
- https://github.com/Drakkar-Software/OctoBot
- https://www.octobot.cloud/en/guides/octobot-trading-modes/grid-trading-mode
- `D:\rust\nuubot\nuubot\webgui\sweeps\list.py`
- `D:\rust\nuutrader2-web`
- `D:\rust\nuubot_webgui`
