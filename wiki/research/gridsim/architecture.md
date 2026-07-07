# Architecture

Objective: keep the first simulator small, reproducible, and compatible with eventual `nuubot2` concepts.

This repo should not become another trading engine rebuild. It should produce a clear grid research loop: configure, replay, inspect, rerun, compare.

## Reference Boundaries

Use these references deliberately:

- `D:\rust\nuutrader6` for GHBot grid, hedge, account, simulator, and ledger behavior.
- `D:\rust\nuubot2` for bot config, signaler, executor, risk, chart display, result folder, and proof/report concepts.
- `C:\workspace\data` for this repo's local market data.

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
- `workspace/research/gridsim/bot_<id>/`: persistent config/result evidence.

First simulator can use these names without building a deep framework.

## Current Package Shape

Start with the fewest files that can run and be audited:

```text
research/gridsim/
  botmanager.py  # create/list/get/run bot rows in workspace/research/gridsim/gridsim.db
  config.py      # load and validate run config
  data.py        # DuckDB parquet loaders for prepared market data
  account.py     # equity, capital allocation, liquidation state
  ledger.py      # coordinates order, fill, and position rows
  position.py    # position class and PnL state
  order.py       # order class and status state
  fill.py        # fill class
  runner.py      # drives configured events through one executor
  report.py      # bot_<id>.json, tables, chart payload
  chart.py       # chart baseline payload and chart_display assembly
  chart_items.py # primitive display item helpers shared by components
  signalers/
    manual.py    # signal marker display
    emacross.py  # closed-bar EMA-cross signal generation
  executors/
    grid.py      # grid boxes, level lines, executor markers, fill markers
```

Grid level math is not research-local. GridSim uses
`nuubot.executors.grid.GridExecutor` so the main branch and research branch run
the same grid formula with different parameters. Current GridSim configs pass
`reserve_pct = 5`.

The research-local `account.py`, `ledger.py`, `position.py`, `order.py`, and
`fill.py` remain only because `nuubot2` does not yet have canonical shared
owners for those objects. When canonical accounting modules exist, GridSim
should call them instead of carrying local copies.

Split later only when a file has real competing owners:

```text
research/gridsim/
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
C:\workspace\data\binance\parquet\spot\monthly\klines\<SYMBOL>\<tf>\*.parquet
```

Current larger-window proof source:

```text
C:\workspace\data\nautilus\quotes\BTCUSDT\1m\data\quote_tick\BTCUSDT.BINANCE\*.parquet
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

- `config.toml` as the active editable config copied from the seed template.
- `bot_<id>.json` for config, stats, timings, chart payload, and summary rows.
- `bot_<id>.json` also stores `botruns` plus per-executor stats. A botrun is
  one executor lifecycle from `executor_start` to `executor_stop`; headline
  win/loss/PnL stats use botruns, while positions remain drill-down detail.
- `bot_<id>.json` stores `signals[]` plus all executor lifecycle `events[]`
  with `signal_id`, `signal_ts`, `crossover_bar_ts`, and `signal_bar_ts`.
- `bot_<id>.db` copied into the bot folder for DB inspection.
- `workspace/research/gridsim/gridsim.db` stores live `bot`, `ledgers`, `orders`, `fills`,
  and `positions` tables.
- The DB has no migrations. If the research schema changes, delete `workspace/research/gridsim/gridsim.db` and recreate it.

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

Current GridSim proof keeps the config simple: the template defines Executor 1.
The simulator creates Executor 2 as the opposite-side grid on the same trigger
and stops both on the same boundary/run-end event. This exists to prove long
and short execution paths before broader research parameter tuning.
For signal-driven runs, `grid.entry_price` is not the botrun anchor. Each
executor recalculates its grid upper/lower bounds and levels from the actual
entry quote after the signal: long uses ask, short uses bid.

## Signaler And Regime

First signaler can be manual:

- start at configured time;
- use configured anchor;
- run until configured end or boundary exit.

Current EMA-cross signaler:

- aggregates execution quotes into 1h closed bars;
- calculates EMA fast/slow on closed bars only;
- treats the crossed closed bar as `crossover_bar`;
- emits the signal at the next bar open, stored as `signal_bar_ts`;
- requires executor entry on a quote timestamp strictly greater than
  `signal_ts`;
- anchors the executor grid from the actual entry quote after that signal, not
  from the template `grid.entry_price`;
- consumes each `signal_id` once to start the paired Executor 1 and Executor 2
  lifecycle.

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
- current owners are `research/gridsim/signalers/manual.py`,
  `research/gridsim/signalers/emacross.py`, and
  `research/gridsim/executors/grid.py`; `research/gridsim/chart.py` only
  assembles the baseline chart payload.
- report HTML is a renderer only. It must not know grid, hedge, or signaler internals beyond primitive item shapes.
- Apache ECharts is the first renderer. It draws candles, boxes, level lines, fill markers, crosshair, and linked zoom.
- chart colors and primitive style defaults come from
  `nuubot.core.chart_settings`, matching the main `nuubot2` report.
- chart generation validates generated OHLC against source quote ranges and
  raises on impossible values. It does not repair, clamp, or hide bad data.

Current first report model shape:

```text
bot_<id>.json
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
- lower panel: Executor 2, currently an opposite-side grid that starts and
  stops on the same timestamps as Executor 1;
- both panels share x-axis, y-axis min/max, crosshair, and dataZoom.
- large execution datasets are chart-aggregated to hourly candles for report size, while replay can still run on finer quote events.
- quote-only replay data does not contain traded volume. Reports use matching
  Binance kline parquet volume from `C:\workspace\data\parquet\<SYMBOL>\1s\`
  when available, and never substitute quote-row counts as volume.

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

Every created bot owns one folder. The template can come from anywhere, but
`create` copies it into that folder as `config.toml`; later reruns read the
bot-local config.

```text
workspace/research/gridsim/bot_<id>/
  config.toml
  bot_<id>.html
  bot_<id>.db
  bot_<id>.json
  playwright/
```

`bot_<id>.json` must include:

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

The rerun command should be copied into `bot_<id>.json` and visible in the
run's single `bot_<id>.html` file.

Current larger-window proof:

```powershell
./gridsim.sh run 8
```

This writes `workspace/research/gridsim/bot_8/` with 1m quote replay and hourly report candles.
The current `bot_8/config.toml` uses the 9/21 EMA-cross signaler.

## CLI Shape

Keep one obvious command per slice.

Initial commands:

```powershell
./gridsim.sh -f smoke_long_grid.toml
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

- Update `wiki/research/gridsim/requirements.md` when user intent, scope, scenarios, or acceptance changes.
- Update `wiki/research/gridsim/architecture.md` when module ownership, data flow, result layout, or command shape changes.
- Add a short result note or report link when a proof run becomes canonical.
- Keep generated reports under `workspace/research/gridsim/bot_<id>/`, not in `wiki/`.
- Do not let screenshots or transcript interpretation remain only in chat.

## Known Open Design Choices

- Shared account versus separate accounts for long+short combo runs.
- Default full replay fill model.
- Exact liquidation model while margin tiers are ignored.
- Whether initial seeding should exactly mimic GHBot or be a simpler explicit mode.
- First canonical symbol/window for repeatable proof.
