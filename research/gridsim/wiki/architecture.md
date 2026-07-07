# Architecture

Objective: keep the first simulator small, reproducible, and compatible with eventual `nuubot2` concepts.

This repo should not become another trading engine rebuild. It should produce a clear grid research loop: configure, replay, inspect, rerun, compare.

## Reference Boundaries

Use these references deliberately:

- `D:\rust\nuutrader6` for GHBot grid, hedge, account, simulator, and ledger behavior.
- `D:\rust\nuubot2` for bot config, signaler, executor, risk, chart display, result folder, and proof/report concepts.
- `D:\workspace\data` for this repo's local market data.

Do not copy either repo wholesale. Reuse concepts and formulas only where they shorten the path to a working simulator.

## Core Flow

```text
config
  -> data loader
  -> market replay
  -> signaler
  -> executor(s)
  -> account(s)
  -> ledger
  -> risk/liquidation checks
  -> metrics
  -> chart display
  -> result folder
```

Interactive chart flow:

```text
chart box / grid edits
  -> grid config
  -> replay request
  -> run result
  -> updated overlays, fills, equity, stats
```

## Concepts To Keep From nuubot2

- `Bot`: one configured run.
- `BotConfig`: validated config for one run.
- `Signaler`: produces entry, anchor, regime, or filter signals.
- `Executor`: owns trade behavior, orders, fills, and executor chart display.
- `Risk`: owns drawdown, liquidation, kill band, and pause/exit decisions.
- `chart_display`: flat primitive display items emitted by components and drawn by the chart.
- `workspace/research/gridsim/results/<run_id>/`: persistent result evidence.

First simulator can use these names without building a deep framework.

## Initial Package Shape

Start with the fewest files that can run and be audited:

```text
gridsim/
  botmanager.py  # create/list/get/run bot rows in workspace/db/research.db
  config.py      # load and validate run config
  data.py        # DuckDB parquet loaders for prepared market data
  grid.py        # grid level math and cycle rules
  account.py     # equity, capital allocation, liquidation state
  ledger.py      # coordinates order, fill, and position rows
  position.py    # position class and PnL state
  order.py       # order class and status state
  fill.py        # fill class
  runner.py      # drives configured events through one executor
  report.py      # result.json, tables, chart payload
  chart.py       # chart baseline payload and chart_display assembly
  chart_items.py # primitive display item helpers shared by components
  signalers/
    manual.py    # manual signal marker display
  executors/
    grid.py      # grid boxes, level lines, executor markers, fill markers
```

Split later only when a file has real competing owners:

```text
gridsim/
  signalers/
    manual.py
    regime.py
  executors/
    grid.py
    hedge.py
    combo.py
  risk/
    liquidation.py
    exposure.py
  web/
```

No factories, adapters, or compatibility wrappers until a second real implementation exists.

## Data Loader

`data.py` owns:

- resolving `data_root`, symbol, timeframe, start, and end;
- finding parquet files;
- querying parquet through DuckDB;
- returning sorted execution events;
- decoding prepared Nautilus fixed-precision quote prices when `source = "nautilus_quotes"`;
- exposing source file paths in the result.

Initial parquet location:

```text
D:\workspace\data\binance\parquet\spot\monthly\klines\<SYMBOL>\<tf>\*.parquet
```

Current larger-window proof source:

```text
D:\workspace\data\nautilus\quotes\BTCUSDT\1m\data\quote_tick\BTCUSDT.BINANCE\*.parquet
```

The loader should not assume only BTC forever, but BTCUSDT prepared quotes are the first proven larger-window dataset.

## Replay Clock

The first replay clock uses 1s OHLCV rows as execution events.

Each event carries:

- timestamp;
- open;
- high;
- low;
- close;
- volume;
- optional derived mid price.

Fill model should be explicit in config:

- `close_cross`: GridAlyzer-compatible estimate mode.
- `ohlc_touch`: fill if the 1s high/low touches a level.
- `synthetic_quote`: later mode using prepared bid/ask quotes.
- `nautilus_quotes`: current prepared bid/ask quote parquet path used by `btc_q1_2025_grid.toml`.

Default recommendation for full replay: `ohlc_touch` with conservative handling when a single 1s candle touches multiple levels and ordering is ambiguous.

## Grid Math

Arithmetic levels:

```text
step = (upper - lower) / (levels - 1)
level[i] = lower + step * i
```

Log levels:

```text
ratio = upper / lower
level[i] = lower * ratio ** (i / (levels - 1))
```

GHBot-style bounds:

```text
upper = anchor * (1 + upper_bound_pct / 100)
lower = anchor * (1 - lower_bound_pct / 100)
active_levels = levels - 2
capital_per_level = effective_investment / active_levels
```

Cost model:

```text
fee_cash = notional * fee_pct
slippage_cash = notional * slippage_pct
net_cycle_pnl = gross_cycle_pnl - entry_fee - exit_fee - entry_slippage - exit_slippage
```

GridAlyzer fast estimate:

```text
estimated_crossing_pnl = spacing / 2 - (2 * fee_per_side * price)
```

Keep this estimate separate from ledger PnL.

## Ledger

The simulator uses the same accounting nouns as `nuutrader6` and `nuubot2`:

```text
Account -> Ledger -> Position -> Order -> Fill
```

`account.py` owns:

- account equity;
- available capital;
- allocated margin/capital;
- leverage settings;
- account-level realized and unrealized PnL;
- liquidation state;
- routing order intents into the ledger.

`ledger.py` owns the accounting rows:

- orders;
- fills;
- positions;
- completed grid cycles;
- fees;
- slippage;
- realized PnL;
- unrealized PnL;
- net PnL;
- equity;
- liquidation events.

Use the `nuutrader6` account/ledger as the behavior reference, but do not port PostgreSQL persistence into the first simulator. A result-folder JSON/SQLite file is enough until there is a real query need.

Current first persistence:

- `result.json` for config, stats, timings, and summary rows.
- `orders.jsonl`, `fills.jsonl`, and `positions.jsonl` in the result folder.
- `workspace/db/research.db` stores `bot`, `ledgers`, `orders`, `fills`, and `positions` tables.
- The DB has no migrations. If the research schema changes, delete `workspace/db/research.db` and recreate it.

## Executors

### Grid Executor

Owns:

- grid level generation;
- initial seeding decision;
- entry order placement;
- exit order placement;
- re-entry after completed cycle;
- boundary exit;
- chart display for grid box and levels.

It does not own:

- market data loading;
- global result writing;
- indicator/regime calculation;
- portfolio-wide optimizer fanout.

### Hedge Executor

Later slice. Owns:

- hedge trigger;
- entry;
- take profit;
- stop loss;
- cooldown;
- chart display for hedge entry/exit/risk.

Use `nuutrader6` GHBot hedge as the reference.

### Combo Executor

Later slice. Owns coordinating multiple executors in one run:

- grid plus hedge;
- long grid plus short grid;
- separated or overlapping grids;
- shared anchor;
- leg-level and combined metrics.

The combo executor should not hide child leg results. Every leg needs separate PnL, exposure, fees, and liquidation state.

## Signaler And Regime

First signaler can be manual:

- start at configured time;
- use configured anchor;
- run until configured end or boundary exit.

Later signalers:

- low-volume zone entry;
- Hurst exponent;
- realized volatility;
- slope/ADX;
- moving average distance from anchor;
- drawdown/exposure state.

Regime output should be simple:

```text
range     -> allow neutral/mean-reversion grid
trend     -> allow directional/asymmetric grid or shrink opposite side
unclear   -> reduce size or pause
```

Hurst is one vote only.

## Risk

Risk owns:

- capital allocation checks;
- max drawdown;
- liquidation checks;
- kill bands;
- max net delta/exposure;
- max level count or max open position count;
- pause/no-trade decisions.

Risk should be called by replay/executor before opening new exposure and after each fill.

First liquidation model can be simple:

```text
long_liquidation_price ~= entry_price * (1 - 1 / leverage)
short_liquidation_price ~= entry_price * (1 + 1 / leverage)
```

Replace this later if an exchange-specific formula becomes required.

## Analyzer

`analyzer.py` has two paths.

Fast estimator:

- reproduces the GridAlyzer lookback scan;
- tests `min_grid_lines..max_grid_lines`;
- estimates crossing PnL;
- returns best grid count, spacing, range, trade count, breakeven spacing, and projection levels.

Full optimizer:

- generates candidate configs;
- runs replay;
- scores results;
- writes comparable result rows.

Scoring should include:

- net PnL;
- EV and EV percent;
- max drawdown;
- liquidation count;
- fees and slippage;
- trade count;
- exposure/net delta;
- robustness across windows.

## Chart And App

Use the `nuubot2` chart model:

- chart owns baseline OHLCV, volume, axes, crosshair, and readout;
- components emit primitive display items;
- frontend renders `line`, `marker`, and `box`.
- signaler display items and executor display items are built in their owning modules and then combined into a bot's `chart_display`.
- current owners are `gridsim/signalers/manual.py` and `gridsim/executors/grid.py`; `gridsim/chart.py` only assembles the baseline chart payload.
- report HTML is a renderer only. It must not know grid, hedge, or signaler internals beyond primitive item shapes.
- Apache ECharts is the first renderer. It draws candles, boxes, level lines, fill markers, crosshair, and linked zoom.

Current first report shape:

```text
result.json
  chart
    settings
    categories
    ohlcv
    candles
    price_axis        # one shared price min/max for every price subchart
    panels[]          # visible subcharts, each points at one bot key
    bots.<name>
      positions
      orders
      fills
      chart_display[] # line/marker/box primitives owned by components
```

The first ECharts proof renders two price subcharts over the same candle stream:

- top panel: current grid bot candles plus grid box, levels, signals, entries, and exits;
- lower panel: second bot or hedge placeholder candles with no bot-specific overlays yet;
- both panels share x-axis, y-axis min/max, crosshair, and dataZoom.
- large execution datasets are chart-aggregated to hourly candles for report size, while replay can still run on finer quote events.

Minimum chart display items:

- grid bounds box;
- grid level lines;
- entry markers;
- exit markers;
- liquidation markers;
- equity curve;
- anchor line;
- leg labels for long, short, hedge, and combo runs.

Interactive editing:

- drawing a box creates a candidate grid config;
- dragging a box updates upper/lower/time bounds;
- changing level count redraws levels;
- changing arithmetic/log spacing redraws levels;
- rerun uses the current chart-derived config.

ECharts is already proven in `nuubot2` reports. Use it first unless a real blocker appears.

## Result Layout

Every run writes a result folder:

```text
workspace/research/gridsim/results/<run_id>/
  config.toml
  result.json
  orders.jsonl
  fills.jsonl
  positions.jsonl
  report_<run_id>.html
```

`result.json` must include:

- run ID;
- created timestamp;
- command;
- config;
- data root;
- source files;
- symbol;
- timeframe;
- start/end;
- cost settings;
- leverage settings;
- summary metrics;
- timing seconds;
- version of the result schema.

The rerun command should be copied into `result.json` and visible in the run's
single `report_<run_id>.html` file.

Current larger-window proof:

```powershell
./gridsim.sh -f btc_q1_2025_grid.toml
./gridsim.sh run 5
```

This writes `workspace/research/gridsim/results/bot_5_btcusdt_2025-01-01_2025-03-31/` with 1m quote replay and hourly report candles.

## CLI Shape

Keep one obvious command per slice.

Initial commands:

```powershell
./gridsim.sh -f btc_long_grid_demo.toml
./gridsim.sh run 1
./gridsim.sh get 1
./gridsim.sh list
```

Plain template names resolve under `workspace/research/gridsim/templates/` when using the repo-root `./gridsim.sh`.

## Development Gates

Each stage must leave one runnable proof.

1. Grid math self-check.
2. Single-grid replay over a tiny window.
3. Full-period grid replay with result folder.
4. Chart report showing levels, fills, and equity.
5. Fast analyzer choosing settings from a lookback window.
6. Grid plus hedge replay.
7. Long plus short grid replay.
8. Placement/sizing/spacing sweep.

Do not start a later gate if the earlier result cannot be rerun.

## Documentation Rules

- Update `wiki/requirements.md` when user intent, scope, scenarios, or acceptance changes.
- Update `wiki/architecture.md` when module ownership, data flow, result layout, or command shape changes.
- Add a short result note or report link when a proof run becomes canonical.
- Keep generated reports under `workspace/research/gridsim/results/`, not in `wiki/`.
- Do not let screenshots or transcript interpretation remain only in chat.

## Known Open Design Choices

- Shared account versus separate accounts for long+short combo runs.
- Default full replay fill model.
- Exact liquidation model while margin tiers are ignored.
- Whether initial seeding should exactly mimic GHBot or be a simpler explicit mode.
- First canonical symbol/window for repeatable proof.
