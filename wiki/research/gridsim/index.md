# GridSim Research

Purpose: run GridSim as branch-scoped research while reusing canonical
`nuubot2` components where they already exist. Experimental simulator/report
code can live here until it proves useful; common fixes belong in shared
`nuubot/**` code and should be migrated back to `main`.

This research exists because GridSim and `nuubot2` now share the same direction:

- grid bot replay over local historical crypto data;
- account, ledger, position, order, and fill accounting;
- shared `nuubot.executors.grid` grid math;
- signaler-owned and executor-owned `chart_display` primitives;
- Apache ECharts reports with synchronized candlestick subcharts;
- research bot folders under `workspace/research/gridsim/bot_<id>/`;
- research templates under `workspace/research/gridsim/templates`;
- prepared quote parquet as a replay source.

Research-only source lives under:

```text
research/gridsim/
```

Tracked proof artifacts for this research live under:

```text
workspace/research/gridsim/
```

Root command:

```powershell
./gridsim.sh -f smoke_long_grid.toml
./gridsim.sh run 1
```

When run through the root command, GridSim uses:

- templates: `workspace/research/gridsim/templates/`
- bot folders: `workspace/research/gridsim/bot_<id>/`
- DB: `workspace/research/gridsim/gridsim.db`

Templates are seed files. `create` copies the seed into the bot folder as the
active editable config, and later `run` commands read that bot-local copy.
Each bot keeps its config and artifacts together:

```text
workspace/research/gridsim/bot_<id>/
  config.toml
  bot_<id>.html
  bot_<id>.db
  bot_<id>.json
  playwright/
```

The HTML is the standalone report. The copied DB, config, and JSON are
debug/reference artifacts. Playwright screenshots belong under the run's
`playwright/` subfolder. The report layout is:

- report title with run id, risk, signaler, executor, symbol, window, and duration;
- one overall summary, then one summary per executor, using botrun-level
  win/loss/PnL where each `executor_start` to `executor_stop` lifecycle is one
  botrun;
- ECharts chart with two taller price panels, one MT5-style balance/equity
  subchart under each price panel, and one shared volume panel;
- expandable executor table with start, stop, botrun count, starting price, positions, and PnL;
- nested configuration, grid levels, positions, orders, and fills tables.

Every report table is filterable and sortable. Rows with nested content use a
first-column chevron. Table filters live on the same line as the table title
and align right. Report typography should stay light, with heavier weight
reserved only for values that need quick scanning. PnL values use two decimals
and green/red sign coloring. Report charts let ECharts auto-scale the y-axis
from the rendered candles instead of forcing a fixed full-run price range.
For prepared quote replays, the volume panel uses local Binance kline parquet
volume from `C:\workspace\data\parquet\<SYMBOL>\1s\` when those files exist;
quote-row counts must not be shown as volume.
GridSim report charts use the shared `nuubot.core.chart_settings` defaults so
the candle, volume, signal, fill, overlay, and equity styling stays aligned
with the main `nuubot2` report. The current default is the MT5-outline candle
look.
Grid level rows include level, allocated investment, size, buy/sell prices,
fees, cycle PnL, and boundary-loss estimate. Grid allocation keeps 5% of the
configured investment as reserve, then divides the remaining 95% across active
buy levels only. Boundary levels `0` and the top level are still shown, but
they have no allocated investment, size, buy price, or sell price.
Grid percentage config is signal-relative: `sigdir_pct` is the bound in the
signal direction and `oppdir_pct` is the opposite bound. For long entries,
`sigdir_pct` sets the upper bound and `oppdir_pct` sets the lower bound. For
short entries, `sigdir_pct` sets the lower bound and `oppdir_pct` sets the
upper bound.

EMA-cross signals follow the same no-lookahead timing contract as the main
`nuubot2` proof path:

- GridSim uses `nuubot.signalers.emacross.emacross.build_emacross_rows()` and
  `check()` for EMA-cross calculations; it does not carry separate EMA-cross
  math.
- `crossover_bar`: the closed bar where fast/slow EMA actually crosses.
- `signal_bar`: the next bar; the signal is emitted at this bar open after the
  crossover bar is confirmed closed.
- `entry`: the paired executors can start only on a quote timestamp strictly
  greater than the signal timestamp.
- grid upper/lower bounds and levels are recalculated per executor botrun from
  that executor's actual entry quote. Template `grid.entry_price` is only a
  fallback/display anchor for signal-driven runs.
- each `signal_id` is consumed once to start Executor 1, plus Executor 2 when
  `general.opp_executor = true`; stale or duplicate signals cannot re-enter.

`bot_<id>.json` stores `signals[]` and executor lifecycle `events[]` with
`signal_id`, `signal_ts`, `crossover_bar_ts`, and `signal_bar_ts` so timing can
be audited without reading the HTML.
It also stores `signaler_rows[]`, the standard EMA-cross rows used by both
runtime signal emission and crossover chart dots.

Use it as a research lane, not production code. The current production path
remains the normal `nuubot2` package layout under `nuubot/**`. GridSim should
not carry copies of shared code when a canonical component exists.

Durable detail pages:

- [Requirements](requirements.md)
- [Architecture](architecture.md)

Copied screenshots are temporary and live in the repo-root `ss/` folder as `ss17.jpg` through `ss26.jpg`.

## Current Proof

The current research runner proved:

```powershell
./gridsim.sh run 8
```

It generated the current Q1 2025 BTCUSDT EMA-cross report with:

- prepared 1m Nautilus quote parquet replay;
- `[signaler] signal_kind = "emacross"` with active params under
  `[signaler.emacross]`: `ema_fast = 9`, `ema_slow = 21`,
  `interval_signal = "1h"`, `ema_regime = 200`, and
  `interval_regime = "4h"`;
- 2 synchronized price panels, each 50% taller than the first report pass;
- an MT5-style balance/equity subchart under each price panel;
- one shared volume panel;
- panel labels `Executor 1` and `Executor 2`;
- `general.opp_executor = true`, so Executor 2 starts as the opposite-side grid
  and uses the same start/stop timestamps as Executor 1;
- Executor 1 follows the EMA-cross signal side/settings; Executor 2 has no
  separate config and is generated only as the opposite-side proof leg;
- report headline wins/losses are by executor botrun, not internal grid
  position rows;
- signal markers are shown on both executor subcharts;
- EMA fast/slow lines are signaler-owned chart display items and are shown on
  each executor price panel for EMA-cross runs;
- bull/bear crossover X markers are signaler-owned chart display items from the
  standard EMA-cross rows; signal triangles remain on the later signal bar;
- each grid box has a top label like `#15 Long +34 (5.00%) [3.45%]`, matching
  the executor-local botrun number, side, rounded net PnL, net profit
  percentage, and simple APR percentage; botrun id and side render neutral
  while the PnL fragment is green for `>= 0` and red for `< 0`;
- grid boxes and grid level lines are colored by executor botrun net PnL, not
  by long/short side: green for `>= 0`, red for `< 0`;
- each executor account panel renders two precomputed series: Balance in blue
  and Equity in green, matching the MT5 balance/equity convention;
- shared x-axis and ECharts y-axis auto-scaling;
- one standalone `bot_<id>.html` file plus `config.toml`, `bot_<id>.db`,
  and `bot_<id>.json`.
- Performance and Win/Loss cards include precomputed Net Profit % and APR.
  Botrun rows and grid box labels include botrun-level Net Profit % and APR.
  APR is simple annualization from elapsed duration, not compounding. Report
  HTML and chart JS only display these precomputed values.

Latest bot 8 proof stats after the APR/Net Profit % update:
`combined_botruns=46`, `positions=644`, `orders=1702`, `fills=1288`,
`wins=24`, `losses=22`, `net_pnl=240.79338459`,
`net_profit_pct=2.40793385`, `apr_pct=2.41953898`.

## Integration Intent

Keep these ideas:

- component-owned chart items;
- two-panel and later multi-panel ECharts report layout;
- shared price scale across executor subcharts;
- simple research templates for scenario replay;
- small manual verifier path that can be compared against Nautilus.

Do not blindly copy:

- duplicate account, ledger, order, fill, or position code if `nuubot2` already has a better owner;
- generated result files;
- SQLite runtime state;
- local virtual environments or caches.

