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
- [Botrun Analysis](botrun_analysis.md)
- [Sweep Results DB](sweep_results_db.md)

## Market-Regime Test Windows

Sweep research should include both favorable trend periods and stress periods,
so a candidate executor is not judged only on one BTC market regime. The
current BTCUSDT quarter set for Sweep 1 uses local daily parquet data and
covers three bull quarters plus three bad/crash quarters:

- Classic bull, `2020-10-01` to `2020-12-31`: tests a clean strong trend
  after 2020 accumulation; BTC quarterly return was about `+168.39%` with
  about `-10.55%` max close drawdown.
- Volatile bull, `2021-01-01` to `2021-03-31`: tests a strong but choppy bull
  run; return about `+103.09%`, max close drawdown about `-25.17%`.
- Modern bull, `2024-01-01` to `2024-03-31`: tests a newer ETF-era bull move;
  return about `+68.58%`, max close drawdown about `-15.72%`.
- Crash quarter, `2021-04-01` to `2021-06-30`: tests the classic 2021 crash;
  return about `-40.34%`, max close drawdown about `-50.32%`.
- Black swan bear, `2022-04-01` to `2022-06-30`: tests severe 2022
  deleveraging/contagion conditions; return about `-56.18%`, max close
  drawdown about `-59.27%`.
- Recent bear, `2025-10-01` to `2025-12-31`: tests a newer bearish quarter;
  return about `-23.15%`, max close drawdown about `-32.02%`.

Use this set to test whether a strategy only works in clean bull conditions,
survives crash/death regimes, and remains usable in newer market structure.

Named date ranges are owned by `research/gridsim/daterange.py`. Sweep configs
should reference range names instead of repeating start/end dates when the
window is reusable. The sweep DB stores `date_range_name`, `date_range_start`,
and `date_range_end` as first-class dimensions in `sweeprun_result` and
`sweeprun_executor_result`, while variable strategy sections are kept in
`signaler_config_json`, `executor_config_json`, and `risk_config_json`.
Aggregations remain query-time concerns; no OLAP cube or pre-aggregated result
tables are created.

Create a new sweep when the research dimension changes, such as adding a Hurst
exponent filter, adding a momentum filter, changing the signaler family,
adding a regime gate, or introducing a new executor behavior. If the dimension
already belongs to that sweep, updating the values in the existing
`sN.config.toml` and rerunning the same sweep is acceptable. Standard
comparison output should include both period rows and a rollup row for the same
executor/signaler package across all periods.

## Botrun Failure Analysis

Focused botrun analysis is the workflow for explaining why a specific executor
lifecycle won, lost, or failed to behave as expected. Use
`research.gridsim.botrun_analysis` to generate a trimmed JSON/HTML report for
one botrun plus nearby context candles. The report reuses the standard GridSim
chart/report renderer and adds a display-only Botrun Review table when
annotation fields are present.

The run-local `botruns` table owns review annotations:
`analysis_status`, `failure_category`, `failure_subcategory`,
`failure_reason`, `failure_description`, `wrong_assumption`,
`failure_tags_json`, `what_could_be_done`, `suggested_action`,
`review_confidence`, `reviewed_at`, and `reviewed_by`. The short
`positions.trade_failure_reason` column mirrors the botrun reason for quick
position-table scanning; the botrun row remains the primary analysis unit.

For EMA-cross research, write reviews around the failed assumption. Example:
if a loss shows that the crossover did not produce durable trend continuation,
record the short reason as `EMA cross failed to continue`, the broad category
as `whipsaw_crossback` or `signal_no_followthrough`, and the wrong assumption
as the trend-change thesis that failed. Repeated wrong assumptions should
drive new sweeps such as momentum, Hurst/chop, regime, stop-width, or signaler
replacement tests.

## Experiment Memory

GridSim research should preserve both winners and rejected ideas. Each variant
should be tied back to its symbol, date range, market tags, signaler, executor
kind, key params, costs, result facts, and review notes. Do not delete or hide
failed variants merely because they performed poorly; mark them as parked or
rejected with the observed failure mode and the condition where it failed.
Only revisit a rejected idea when there is a new hypothesis, new data window,
new symbol class, or a code/accounting fix that makes the previous result no
longer comparable.

Research hygiene rules:

- Test across multiple periods, symbols, and market regimes before promoting a
  variant into a baseline executor.
- Record fees, slippage, position sizing, APR basis, drawdown basis, and
  runtime skips so results are auditable.
- Avoid cherry-picking one favorable window; comparisons should show period
  rows plus combined rows.
- Treat broad parameter searches as data-mining risk. Prefer stable regions
  over single sharp winners.
- Keep experimental signaler/executor pairings isolated until the evidence is
  strong enough to bake the idea into an original executor.

## Pbot Pyramid Rule

Sweep 2 `pbot` uses equal-size pyramid units. After price reaches the first
`+1R` add level, the shared basket stop must be breakeven-or-better after
commission and slippage, so the cascade cannot turn into a losing basket under
the simulator's modeled stop execution. After the first add, the stop trails
by `0.5R` in the winning direction; if price reaches `+2R`, `+3R`, or further,
the locked basket profit increases with the move.

## Tradebot Baseline

Sweep 3 introduces the plain `tradebot` executor: one entry, one stop, one
target, and one exit. It uses the same EMA-cross signaler and named date ranges
as Sweeps 1 and 2, while varying ATR-based `R` size and reward multiple. The
initial baseline keeps trailing-stop loss disabled; after the plain R:R sweep
is measured, TSL can be tested as a separate executor parameter family. The
goal is to optimize this simple tradebot into the baseline executor used to
judge more complex grid or pyramid executors.

## Simulator Runner Family

The original `ManualGridRunner` and executor kinds (`grid`, `pbot`,
`tradebot`) stay as the parity baseline. Simulator-backed executors use new
executor kinds and a new runner path:

- `simgridbot` uses the grid family and reads `[executor.grid]`.
- `simpbot` uses the pbot family and reads `[executor.pbot]`.
- `simtradebot` uses the tradebot family and reads `[executor.tradebot]`.

`research/gridsim/executor_registry.py` owns this family mapping and the
manual-versus-sim runner routing. `research/gridsim/runner_select.py` is the
shared dispatch point used by direct bot runs and sweepruns.

The simulator is account-owned. Executors submit through `SimAccount`, which
owns open orders, crossing, fills, cancellations, rejected orders, fees, and
slippage. To preserve the existing report and sweep DB contract, the simulator
writes those decisions through to the existing per-executor `Ledger`, `Order`,
`Fill`, and `Position` objects. Report-visible balance/equity and drawdown
remain derived by `account_series()` from the ledger fills and quote rows.

Quote processing follows a no-lookahead snapshot rule: at each quote, only
orders open before the quote phase are eligible to cross. Orders created by
fill callbacks, such as a grid take-profit after an entry fill, wait until the
next quote. Signal entries also preserve the existing EMA-cross no-lookahead
contract: a signal can enter only on a quote timestamp strictly greater than
the signal timestamp.

Report drawdown/equity stats should preserve executable bid/ask quote fields
when marking open positions. Do not collapse equity rows to midpoint-only
values, or max drawdown and Calmar-style comparisons can understate risk.

Smoke sweeps created for the simulator runner:

- Sweep 8: manual grid, January 2021, Sweep 1 core settings.
- Sweep 9: `simgridbot`, January 2021, same settings as Sweep 8.
- Sweep 10: manual grid, Q1 2021, Sweep 1 core settings.
- Sweep 11: `simgridbot`, Q1 2021, same settings as Sweep 10.
- Sweep 12: `simpbot`, January 2021, Sweep 2 core settings.
- Sweep 13: `simtradebot`, January 2021, Sweep 3 core settings.

Sweeps 8-13 completed on `2026-07-10` and populated the fixed fact tables.
The manual/sim grid pairs matched numerically on these smoke windows, with the
primary executor name changing from `gridbot` to `simgridbot` as intended.

`trailing-tradebot` is a distinct executor kind in the tradebot family. It uses
the same `[executor.tradebot]` sizing and ATR risk fields, but disables the
fixed target and exits only when a `1R` trailing stop is reached. The shared
tradebot report table should show the reward multiple as `na` and show a
Trailing Stop row instead of a Target row for this executor.

First full Sweep 3 rerun completed 432/432 rows on `2026-07-09`. The best
profit rows were ATR-based `1R` with `3R` targets during the 2021 crash
window. In the Volatile bull window where Sweep 1 grid was weak, Sweep 2 pbot
was the cleaner low-drawdown executor while Sweep 3 tradebot captured more
profit only with much larger drawdown.

Sweep 14 completed 120/120 rows on `2026-07-10` as the five-year
`trailing-tradebot` validation against Sweep 6. The best trailing package was
`EMA 7/21/200, ATR 2.0, 1R TSL`: total PnL `1938.88`, average window APR
`3.87%`, worst DD `1230.67` (`11.66%`), profitable periods `3/5`. The existing
Sweep 6 fixed-target tradebot package `EMA 7/21/200, ATR 1.0, RR 3.0` still
leads on total PnL and average APR: `2055.36`, `4.11%`, worst DD `1284.58`
(`12.60%`), profitable periods `4/5`.

Latest Sweep 1 six-regime result on `2026-07-09`: evaluate the primary
Executor 1 only. Combined results are not candidate strategy results because
the opposite/mirror Executor 2 is research-only and materially drags aggregate
PnL. `ema_regime = 200` dominated `100`; `11/21 + 200` had the highest total
Executor 1 PnL, while `9/21 + 200` was the cleaner robust candidate with lower
worst drawdown across the six windows.

A short same-side cooldown after a losing lower-bound stop is a promising next
risk rule. A post-run approximation suggests about `12h` is enough to block
the bad immediate re-entry seen in the `11/21 + 200` Volatile bull case without
skipping many recovery winners. This still needs a real simulator rule and
controlled rerun before it is considered confirmed.

Name the risk-owned rule `entry cooldown`: a `lower_bound` loss means the
EMA-cross continuation entry failed, often because the market reversed or
entered unstable chop. After that event, pause same-side entries long enough
for the market to settle, initially about `12h`. Keep the first version scoped
to same-side re-entry rather than blocking all signals. The executor should
report the botrun stop reason, side, timestamp, and PnL; risk should decide
whether the next signal is allowed to start a new executor lifecycle.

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
  Summary APR is simple annualization over the configured run window, not only
  the active botrun span. Date-only `end` values include the whole end day,
  matching the data loader. Botrun APR remains a botrun-duration label.
  Summary facts store `duration_seconds`, `active_duration_seconds`, and
  `apr_basis` so the APR basis is auditable. Report HTML and chart JS only
  display these precomputed values.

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
