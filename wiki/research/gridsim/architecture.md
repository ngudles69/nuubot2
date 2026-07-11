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

## Config Shape

GridSim uses one active signaler and one active executor per config. The file
may keep unused sibling sections for quick testing, but only the section named
by `signal_kind` or `executor_kind` is loaded by the owning component.

```toml
[general]
name = "btc q1 2025 grid"
symbol = "BTCUSDT"
start = "2025-01-01"
end = "2025-12-31"
opp_executor = true

[signaler]
signal_kind = "emacross"

[signaler.emacross]
ema_fast = 9
ema_slow = 21
interval_signal = "1h"
ema_regime = 200
interval_regime = "4h"

[executor]
executor_kind = "grid"

[executor.grid]
side = "long"
entry_price = 93615.61
investment = 2000
sigdir_pct = 5
oppdir_pct = 10
levels = 11
reserve_pct = 5

[executor.trade]
risk_pct = 2
```

Top-level validation checks the file-level routing shape: `general.symbol`,
`general.start`, `general.end`, optional boolean `general.opp_executor`,
`signaler.signal_kind`, `executor.executor_kind`, `account`, and either `data`
or `events`. Missing `opp_executor` defaults to `false`, so one executor runs
unless the config explicitly enables the opposite-side proof executor. The
active signaler/executor module then validates the params it owns through its
own `validate_params()` function. Old flat `[grid]` and flat EMA-cross params
under `[signaler]` are not active read paths.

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
  sweep.py       # expand one editable sweep config and run its sweepruns
  sweeprun.py    # run one generated config from a clean result folder
  sweeps.py      # small sweep CLI wrapper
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
long upper = anchor * (1 + sigdir_pct / 100)
long lower = anchor * (1 - oppdir_pct / 100)
short upper = anchor * (1 + oppdir_pct / 100)
short lower = anchor * (1 - sigdir_pct / 100)
active_levels = levels - 2
capital_per_level = effective_investment / active_levels
```

GridSim config uses `sigdir_pct` and `oppdir_pct`, not absolute
upper/lower percentage names. The simulator converts those values into
absolute upper/lower bounds only when building the executor plan for the actual
entry side.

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

### Tradebot Family

`tradebot`, `simtradebot`, and `trailing-tradebot` share the tradebot config
family and core one-entry lifecycle. Preserve the configured executor kind as
the result/report executor name where possible; use the executor family only
for shared validation, parser selection, and runner behavior.

`tradebot` uses ATR-based `R`, an initial stop, and a fixed target from
`reward_r_multiple`. `trailing-tradebot` uses the same sizing and ATR fields,
but disables the fixed target, forces a `1R` trailing stop, and exits when that
trailing stop is reached. Reports for `trailing-tradebot` must not display a
fixed target row.

### Experimental Executor Families

Executor kind names may use `family-variant` naming for isolated research
variants. The family selects the config parser, validation, runner behavior,
and report/chart ownership; the full kind is preserved as the result/report
executor name so experiments remain queryable. Examples:

- `pyramidbot`, `pyramidbot-hurst`, and `pyramidbot-momentum` use
  `[executor.pyramidbot]`.
- `gridbot-momentum`, `gridbot-trend`, and `gridbot-meanreversion` use
  `[executor.grid]` when those variants are implemented.

Experimental pairings are allowed to be intentionally narrow. A variant may
require a specific signaler action such as `regime_ema250` or a specific
payload path such as `regimes.ema250.state`. If the signaler does not declare
that capability, the runner must fail at config validation. If a specific
runtime signal lacks a required field or payload path, the runner must record a
`signal_skip` event instead of opening a botrun. Failed variants should remain
documented with the tested symbol/window/params and failure reason, so the
same idea is not retested repeatedly without a new hypothesis.

`pyramidbot` is separate from the existing `pbot` parity executor. It uses
ATR-based `R`, fixed add levels, configured add size multipliers, a basket
profit lock, and a trailing stop after scaling in. The existing `pbot` remains
the known parity baseline unless a tested idea is deliberately promoted.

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
When `general.opp_executor = true`, the simulator creates Executor 2 as the
opposite-side grid on the same trigger and stops both on the same
boundary/run-end event. The opposite executor has no separate config. This
exists to prove long and short execution paths before broader research
parameter tuning.
For signal-driven runs, `grid.entry_price` is not the botrun anchor. Each
executor recalculates its grid upper/lower bounds and levels from the actual
entry quote after the signal: long uses ask, short uses bid.

## Signaler And Regime

Signalers declare a `SIGNAL_LIST` plus field and payload capabilities. The
standard entry actions are `enter_long` and `enter_short`; non-entry actions
such as `regime_change` are stored and displayed but must not start an
executor. Additional signal names and payload paths are open-ended. They are
not centralized into a fixed enum because experimental executors may need
special evidence like `regime_ema250`, `momentum.state`, or
`regimes.hurst.state`.

First signaler can be manual:

- start at configured time;
- use configured anchor;
- run until configured end or boundary exit.

`momregime` is the first structured research signaler. It combines EMA trend
regime, momentum, ATR percentage, entry actions, and regime-change actions. It
keeps flat payload fields for older readers and adds nested fields under
`regimes.*` and `momentum.*` for executor variants that require structured
state.

Current EMA-cross signaler:

- uses the standard `nuubot.signalers.emacross.emacross` implementation;
- loads `interval_signal` and `interval_regime` kline candles from
  `C:\workspace\data\parquet\<SYMBOL>\` for real data runs;
- stores the standard signaler rows, including EMA values, cross, regime
  signal, `signal_id`, and `event_ts_us`; EMA row keys use config names such
  as `ema_fast`, `ema_slow`, and `ema_regime`;
- owns the EMA fast/slow chart display lines and bull/bear crossover X
  markers from those standard rows;
- treats the crossed closed bar as `crossover_bar`;
- emits the signal at the next bar open, stored as `signal_bar_ts`;
- requires executor entry on a quote timestamp strictly greater than
  `signal_ts`;
- anchors the executor grid from the actual entry quote after that signal, not
  from the template `grid.entry_price`;
- consumes each `signal_id` once to start Executor 1, plus Executor 2 when
  `general.opp_executor = true`.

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

The first ECharts proof renders one or two price subcharts over the same candle stream:

- top panel: current grid bot candles plus grid box, levels, signals, entries, and exits;
- lower panel: Executor 2 only when `general.opp_executor = true`; it is an
  opposite-side grid that starts and stops on the same timestamps as Executor 1;
- both panels share x-axis, y-axis min/max, crosshair, and dataZoom.
- large execution datasets are chart-aggregated to hourly candles for report size, while replay can still run on finer quote events.
- quote-only replay data does not contain traded volume. Reports use matching
  Binance kline parquet volume from `C:\workspace\data\parquet\<SYMBOL>\1s\`
  when available, and never substitute quote-row counts as volume.

Minimum chart display items:

- grid bounds box;
- botrun label at the top of each grid bounds box, formatted like
  `#15 Long +34 (5.00%) [3.45%]` with executor-local botrun number, side,
  rounded net PnL, net profit percentage, and simple APR percentage. The
  executor computes the botrun return text and PnL style before emitting chart
  primitives, with PnL `>= 0` rendered green and PnL `< 0` rendered red;
- grid bounds boxes and level lines use the same executor-computed botrun PnL
  style instead of long/short side color;
- grid level lines;
- entry markers;
- exit markers;
- liquidation markers;
- MT5-style account curves: precomputed balance and equity series, rendered as
  blue Balance and green Equity lines;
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

Sweep configs and sweepruns use a separate layout:

```text
workspace/research/gridsim/
  sweeps/
    s1.config.toml
    s2.config.toml
  sweeps.db
  sweepruns/
    sr_1_3/
      sr_1_3.config.toml
      sr_1_3.db
      sr_1_3.html
      sr_1_3.json
```

`s<id>.config.toml` is user-editable and durable. Running a sweep deletes and
rebuilds its generated `sr_<sweep>_<run>/` folders and DB rows. A sweeprun run
always starts from its saved generated config and first deletes derived artifacts
in that sweeprun folder; there is no partial resume path for backtests.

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

This writes `workspace/research/gridsim/bot_8/` with 1m quote replay and
precomputed 15m, 1h, 4h, and 1d report candles. The current
`bot_8/config.toml` uses the nested `[signaler.emacross]` and
`[executor.grid]` shape with `ema_fast = 9`, `ema_slow = 21`,
`interval_signal = "1h"`, `ema_regime = 200`, `interval_regime = "4h"`,
`sigdir_pct = 5`, and `oppdir_pct = 10`.

Report performance metrics include net profit percentage and simple APR. For
botruns, net profit percentage is `net_profit / botrun_investment`. For
executor/overall summaries, net profit percentage is `net_profit /
starting_equity`. Summary APR is the simple annualized rate over the configured
run window:

```text
net_profit_pct * 365d / window_duration
```

Date-only `end` values include the whole end day. Botrun APR remains a
botrun-duration label. Summary facts store `duration_seconds`,
`active_duration_seconds`, and `apr_basis` so query users can see whether APR
used the configured window or a fallback botrun basis.

These metrics are calculated before report rendering. The HTML and chart code
only display precomputed primitive values and text.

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

Sweep commands:

```powershell
./gridsim.sh sweep run 1 --workers 8
./gridsim.sh sweep purge 1
./gridsim.sh sweep list
./gridsim.sh sweeprun run 1 3
```

`sweep run` means generate all sweepruns for that sweep and run every generated
sweeprun. `--workers` controls process-pool fanout. `sweeprun run` is the
single-run debug path over one generated config.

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
