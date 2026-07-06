# Nautilus Proof

## Purpose

Prove `nuubot2` can use Nautilus Trader for BTC backtests, export positions /
orders / fills, store stats, and render an Apache ECharts report.

This is a proof, not a profitable strategy.

## Setup Facts

Confirmed local references:

- `D:\rust\nuutrader9` is the useful install reference.
  - `pyproject.toml` pins `nautilus-trader>=1.228,<1.229`.
  - setup proof used `uv sync`.
- `D:\rust\nautilus` is an incomplete proof/research workspace.
  - no active root `pyproject.toml`.
  - old `.venv` contains `nautilus_trader==1.228.0`.
  - research notes are useful for position/order/fill mapping and `cloid`
    rules.
- `D:\rust\nuubot\wiki\coding\rules.md` is the coding style reference.
  - fail loud.
  - no fake factories.
  - no future scaffolding.
  - direct lifecycle names.
  - short intent comments.

`nuubot2` now installs:

```toml
nautilus-trader>=1.228,<1.229
polars>=1.35,<2
```

## Command

Default proof:

```powershell
uv run python -m nuubot.proof
```

Explicit window:

```powershell
uv run python -m nuubot.proof --symbol BTCUSDT --start 2025-01-01 --end 2025-03-31
```

Data source:

```text
C:\workspace\data\parquet\BTCUSDT\1s\*.parquet
```

The proof reads Parquet only. It does not use ZIP or CSV files.

## What It Builds

Package:

```text
nuubot/
  __init__.py
  proof.py
```

`nuubot.proof` does the full proof:

- loads BTCUSDT 1s Parquet files.
- aggregates 1h and 4h bars.
- calculates 1h EMA 9 / EMA 21 crossover signals.
- calculates 4h EMA 200 regime.
- calculates 4h ATR(10).
- runs two Nautilus backtests:
  - `tradebot`
  - `gridbot`
- exports stats, positions, orders, fills, and timings.
- writes JSON, SQLite, and ECharts HTML.

## Bot Rules

### TradeBot

- Uses 1h EMA 9 / EMA 21 cross and cross-under signals.
- Uses 4h EMA 200 as regime filter.
- Uses 4h ATR(10) as TP distance.
- Uses SL distance = ATR / 3.
- Uses 2% of current cash per entry.
- Uses one Nautilus position per trade.
- Uses one entry order and one exit order.
- Exit order is submitted when TP/SL threshold is crossed.

### GridBot

- Uses the same signal and regime input.
- Starts one long grid on the first valid long signal.
- Uses 11 levels.
- Top and bottom are boundaries.
- 9 internal levels are tradable.
- Bounds are entry price +/- 4h ATR(10) * 1.5.
- Uses 4,750 USDT grid capital.
- Treats 5,000 USDT as committed hedge reserve.
- Does not trade the hedge leg yet.
- Submits one order per grid level.
- Does not combine orders from multiple levels.
- Exits the grid when upper or lower bound is reached.

## Output

Latest default output:

```text
workspace\results\btcusdt_2025-01-01_2025-03-31\
  report.html
  result.json
  result.sqlite3
```

SQLite tables:

```text
stats
positions
orders
fills
timing
```

Latest proof counts:

| table | rows |
| --- | ---: |
| stats | 2 |
| positions | 52 |
| orders | 110 |
| fills | 104 |
| timing | 6 |

Latest proof stats:

| bot | net pnl | net pnl % | bots | positions | orders | fills | win rate |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| tradebot | 3.38272038 | 0.0338272 | 47 | 47 | 94 | 94 | 29.78723404 |
| gridbot | 19.75924384 | 0.19759244 | 1 | 5 | 16 | 10 | 100.0 |

## Bot Executor Stats

Headline wins and losses are by bot executor, not by internal position row.

- TradeBot: one bot is one entry plus one exit. Each closed position is one
  finished bot, so bot count, position count, wins, and losses line up.
- GridBot: one bot is one grid executor run from signal entry to stop/end. It
  can open and close many internal positions. Those internal positions are
  position stats, not independent bot wins/losses.
- Future executors such as DCA bots follow the same rule: compare executor
  instances apples-to-apples by bot-level PnL first, then inspect internal
  positions/orders/fills as drill-down.

Implication: a grid run with 40 profitable internal exits and 5 end-stop losses
is not reported as 40 wins and 5 losses in headline stats. It is one gridbot
with one bot-level outcome, plus internal position detail.

Each generated report page embeds both bot payloads, but the top summary cards
use only the selected page bot:

- `report_tradebot.html`: summary cards read `stats.tradebot`.
- `report_gridbot.html` and `report.html`: summary cards read `stats.gridbot`.

Latest stored timing:

| step | seconds |
| --- | ---: |
| load_data | 0.134476 |
| prepare_nautilus | 0.005940 |
| backtest_tradebot | 0.079337 |
| backtest_gridbot | 0.040397 |
| write_outputs | 0.117371 |
| total | 0.377580 |

Outer command timing:

```text
1.1823837 seconds
```

## Chart

`report.html` renders:

- candlesticks.
- configurable chart settings stored under `config.chart_settings`.
- default candle style is `mt5-outline` with green `#15803d`.
- x-axis reserves 100 empty columns to the right of the last candle for future
  volume-profile display room; these slots have no synthetic candles, volume,
  indicators, or bot markers.
- volume subchart with visible right-side scale.
- equity subchart with one faint 10,000 starting-capital baseline.
- equity is a step line; segments are green above 10,000 and red below 10,000.
- EMA 9.
- EMA 21.
- 4h EMA 200.
- bull signal diamonds are green.
- bear signal diamonds are red.
- entry rings are gray.
- profitable exit rings are green.
- losing exit rings are red.
- TradingView-style top OHLCV readout.
- custom top-right legend on the same row as the OHLCV readout.
- linked crosshair across price, volume, and equity panes.
- bottom time axis on the equity pane, with date breaks plus intraday time.
- dense summary cards above the chart: Info, Performance, Ratios, PnL / Win
  Rate, Wins, Losses.
- lower tabs: Bots, Orders, Config.
- no Fills tab; fills remain persisted in JSON / SQLite for later drill-down.

Current chart run parameters:

```powershell
uv run python -m nuubot.proof --chart-candle-style mt5-outline --chart-candle-color "#15803d"
```

These are shaped to move into a future `[chart]` section in `config.toml`.

The HTML is split by selected bot:

```text
report.html          # gridbot default
report_gridbot.html
report_tradebot.html
```

The chart code is intentionally split into small functions inside the generated
HTML:

```text
chart_create()
chart_add_volume()
chart_add_equity()
chart_add_lines()
chart_add_markers()
```

Browser proof screenshot:

```text
ss\after_gridbot.png
ss\after_tradebot.png
ss\after_tradebot_full.png
```

It uses Apache ECharts from CDN:

```text
https://cdn.jsdelivr.net/npm/echarts@6.0.0/dist/echarts.min.js
```

## Current Limits

- This uses Nautilus `BTCUSDT-PERP.BINANCE` test instrument with Binance
  BTCUSDT Parquet prices. Hyperliquid adapter proof is separate.
- Grid hedge does not place hedge orders yet. The hedge capital is reserved and
  included in the denominator.
- TradeBot TP/SL exits are submitted when bar thresholds cross, not as standing
  bracket orders.
- Stats are intentionally simple. More metrics can be calculated from the
  exported SQLite rows.
- `report.html` is a static proof page, not the final GUI.
