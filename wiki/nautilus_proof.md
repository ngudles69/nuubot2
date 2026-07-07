# Nautilus Proof

## Purpose

Prove `nuubot2` can use Nautilus Trader for BTC backtests, export positions /
orders / fills, store stats, and render an Apache ECharts report.

This is a proof, not a profitable bot.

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
sqlalchemy>=2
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

Bot manager path:

```powershell
uv run python -m nuubot.botmanager create -f btc_tradebot.toml
uv run python -m nuubot.botmanager run 1
```

This stores configured bots in `workspace/db/backtest.db` table `bot`. The first
BTC trade template create returned `bot_id 1`; running it wrote:

```text
workspace\results\bot_1_btcusdt_2025-01-01_2025-03-31\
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
  signalers/emacross/emacross.py
  executors/trade/trade.py
```

`nuubot.proof` does the full proof:

- loads BTCUSDT 1s Parquet files.
- aggregates 1h and 4h bars.
- calls `signalers/emacross/emacross.py` to calculate 1h EMA 9 / EMA 21
  crossover signals, 4h EMA 200 regime, and 4h ATR(10).
- calls `executors/trade/trade.py` for simple trade entry/exit
  decisions.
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
- EMA signals are produced on the closed signal bar.
- The bot stores a generated signal as unused.
- Execution data consumes unused signals only when
  `event.ts_event > signal.ts_event`.
- With 1s execution bars, a signal generated at `01:00:00` can first be used at
  `01:00:01`, not at `01:00:00`.
- Entry orders are limit orders at the execution event price used by the
  executor.
- Pending entry orders become active bots only after Nautilus reports a fill.
- Pending entry orders are canceled on bot stop.
- Uses one Nautilus position per trade.
- Uses one entry order and one exit order.
- Exit order is submitted when TP/SL threshold is crossed.

### GridBot

- Uses the same signal and regime input.
- Starts a long grid on a valid long signal and a short grid on a valid short
  signal.
- Signals are consumed from `on_quote_tick` only when
  `tick.ts_event > signal.ts_event`.
- Uses 11 levels.
- Top and bottom are boundaries.
- 9 internal levels are tradable.
- Bounds are percentage based from entry price:
  - `upper = entry * (1 + upper_pct / 100)`
  - `lower = entry * (1 - lower_pct / 100)`
- Uses `[executor.grid].investment` split across `levels - 2` tradable levels.
- Submits one order per grid level.
- Does not combine orders from multiple levels.
- Exits the active grid when upper or lower bound is reached, cancels resting
  grid orders, market-closes open grid positions, and waits for a later valid
  signal before starting a new grid.
- If the backtest reaches the final loaded quote while a grid is active, the
  grid is closed with `run_end` market orders so result PnL includes remaining
  exposure.
- `tests/test_grid_nautilus_manual_verifier.py` compares real Nautilus fills,
  order status shape, fees, and closed-position PnL against an independent
  manual ledger for a deterministic long+short grid scenario.

## Output

Latest default output:

```text
workspace\results\btcusdt_2025-01-01_2025-03-31\
  report.html
  result.json
  result.sqlite3
```

Bot-manager output adds `bot_<id>_` to avoid clobbering proof runs:

```text
workspace\results\bot_1_btcusdt_2025-01-01_2025-03-31\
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
| positions | 50 |
| orders | 107 |
| fills | 100 |
| timing | 6 |

Latest proof stats:

| bot | net pnl | net pnl % | bots | positions | orders | fills | win rate |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| tradebot | 12.72211887 | 0.12722119 | 45 | 45 | 91 | 90 | 33.33333333 |
| gridbot | 19.75924384 | 0.19759244 | 1 | 5 | 16 | 10 | 100.0 |

## Botrun Stats

Headline wins and losses are by botrun, not by internal position row.

- `botrun`: one executor lifecycle from `executor_start` to `executor_stop`.
- TradeBot: one entry plus one exit is one botrun. Each closed position usually
  maps to one botrun, so botrun count, position count, wins, and losses usually
  line up.
- GridBot: one grid executor run from signal entry to stop/end is one botrun.
  It can open and close many internal positions. Those internal positions are
  position stats, not independent botrun wins/losses.
- Future executors such as DCA bots follow the same rule: compare executor
  lifecycles apples-to-apples by botrun PnL first, then inspect internal
  positions/orders/fills as drill-down.

Implication: a grid run with 40 profitable internal exits and 5 end-stop losses
is not reported as 40 wins and 5 losses in headline stats. It is one botrun
with one botrun-level outcome, plus internal position detail.

Each generated report page embeds both bot payloads, but the top summary cards
use only the selected page bot:

- `report_tradebot.html`: summary cards read `stats.tradebot`.
- `report_gridbot.html` and `report.html`: summary cards read `stats.gridbot`.

Latest stored timing:

| step | seconds |
| --- | ---: |
| load_data | 0.132156 |
| prepare_nautilus | 0.006203 |
| backtest_tradebot | 0.082113 |
| backtest_gridbot | 0.039102 |
| write_outputs | 0.114090 |
| total | 0.373722 |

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
- raw EMA 9 / EMA 21 crossover dots are green.
- raw EMA 9 / EMA 21 crossunder dots are red.
- executor-accepted bull signal arrows are green.
- executor-accepted bear signal arrows are red.
- entry rings are gray.
- profitable exit rings are green.
- losing exit rings are red.
- chart baseline is always drawn first; signaler and executor outputs are
  composed into a flat `chart_display` primitive list. See `wiki/charts.md`.
- TradingView-style top OHLCV readout.
- custom top-right legend on the same row as the OHLCV readout.
- linked crosshair across price, volume, and equity panes.
- bottom time axis on the equity pane, with date breaks plus intraday time.
- dense summary cards above the chart: Info, Statistics, Performance, Win/Loss,
  Wins, Losses, Long, Short, Drawdown.
- Statistics card includes botruns, positions, orders, fills, and canceled
  orders.
- Performance card includes net profit, gross profit, gross loss, expected
  value, profit factor, Sharpe ratio, and recovery factor by botrun.
- Win/Loss card includes win percentage, loss percentage, counts, flats, and
  payoff ratio.
- Wins/Losses cards show distribution and streaks by botrun.
- Long/Short cards show side-specific count, win rate, net profit, average
  profit, max drawdown, profit factor, and Sharpe ratio.
- Drawdown card shows max drawdown, max drawdown percent, total drawdown,
  average drawdown, and longest drawdown streak.
- lower tabs: Bots, Orders, Config.
- no Fills tab; fills remain persisted in JSON / SQLite for later drill-down.

Current chart run parameters:

```powershell
uv run python -m nuubot.proof --chart-candle-style mt5-outline --chart-candle-color "#15803d"
```

These are shaped to move into a future `[chart]` section in `config.toml`.

Single-bot runs write one HTML report:

```text
report.html
```

Combined proof runs with multiple bots may also write `report_<bot>.html` files
so each bot can be inspected separately.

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
- GridBot still lives inside `proof.py` and still uses the old same-bar signal
  entry behavior. Gridhedge/GridBot should not be trusted until it gets the same
  closed-signal plus later-execution-event treatment as TradeBot.
- Binance 1s kline data is not true bid/ask tick data. Use it as 1s execution
  bars in backtest unless a test explicitly documents synthetic quote/trade tick
  conversion.
- TradeBot TP/SL exits are submitted when bar thresholds cross, not as standing
  bracket orders.
- Stats are intentionally simple. More metrics can be calculated from the
  exported SQLite rows.
- `report.html` is a static proof page, not the final GUI.
