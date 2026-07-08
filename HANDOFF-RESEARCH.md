# HANDOFF-RESEARCH.md

Last updated: 2026-07-09

## Focus

- Worktree: `/home/pc/nuunuu/nuubot2`.
- Current lane: GridSim / grid-bot research.
- This handoff is the temporary quick-capture doc. Promote confirmed points to
  `AGENTS.md`, `wiki/project.md`, or focused wiki pages during a later cleanup
  pass.
- Keep GridSim research under `research/gridsim/**`,
  `wiki/research/gridsim/**`, and `workspace/research/gridsim/**`.
- Runtime manager DB: `workspace/research/gridsim/gridsim.db`.
- Root command: `./gridsim.sh`.

## Current Capture

- Status: complete for temporary capture.
- Captured today's context in this handoff before any durable wiki/AGENTS
  cleanup:
  - Sweep 1 quick-start facts and query;
  - defensive pyramid executor principles;
  - explicit rule that pyramid is not DCA and only cascades entries while
    winning;
  - no-modeled-loss-after-first-cascade invariant, with only unforeseen
    black-swan slippage/gap risk treated as an exception;
  - strategy principles are still temporary here; root `AGENTS.md` only has a
    routing pointer into the research workspace, and `wiki/project.md` has not
    yet been updated.

## Current Work

- Status: code and reruns complete for `pbot` v1 and Sweep 2 comparison;
  adversarial review agents are checking code/results before final conclusion.
- Task: start the post-documentation work by making sweep results easier to
  summarize and compare before implementing `pbot`.
- Completed changes:
  - root `AGENTS.md` now points GridSim readers to
    `workspace/research/gridsim/AGENTS.md`;
  - `workspace/research/gridsim/AGENTS.md` points sweep/test evidence readers
    to `workspace/research/gridsim/sweeps/AGENTS.md`;
  - `workspace/research/gridsim/sweeps/AGENTS.md` is the quick index for sweep
    purpose, variations, and result summaries;
  - Sweep 1 is documented as a baseline smoke test for simple EMA-cross plus a
    grid executor with mirrored/opposite-side executor, not a profitability
    claim;
  - added `workspace/research/gridsim/sweeps/AGENTS.md` with Sweep 1 context,
    quick commands, raw SQLite query, and current Executor 1 baseline;
  - added `./gridsim.sh sweep summary [sweep_id] [--executor N] [--sort KEY]
    [--limit N]`;
  - sweep summaries now read config parameters plus compact stats from
    `sweeprun.result_json`;
  - future sweep DB rows now store compact config and per-executor stats;
  - fixed `write_result()` so sweep DB writers can receive executor stats
    without returning full chart/report payloads.
- SQL/heatmap requirement now captured: sweep configs/results should be
  queryable with simple SQL columns, for example `ema_fast`, `ema_slow`,
  `ema_regime`, `net_profit`, and `max_dd`, so result surfaces can plot
  2D/3D parameter heatmaps.
- SQL query views are now available after DB init:
  - `sweeprun_summary` for combined run metrics;
  - `sweeprun_executor_summary` for per-executor metrics.
- Verified query shape:

```sql
select run_no, ema_fast, ema_slow, ema_regime, net_profit, max_dd
from sweeprun_summary
where sweep_id = 1
order by net_profit desc;
```

- Verified Executor 1 baseline query:

```sql
select run_no, executor_index, ema_fast, ema_slow, ema_regime, net_profit, max_dd
from sweeprun_executor_summary
where sweep_id = 1 and executor_index = 1
order by net_profit desc;
```

- Drawdown is now stored in summary stats. `max_dd`/`max_dd_pct` use
  equity-series drawdown over quote-time equity. Botrun-sequence drawdown is
  retained separately as `botrun_max_drawdown` and
  `botrun_max_drawdown_pct`.
- Reran Sweep 1 with equity-series DD:
  `./gridsim.sh sweep run 1 --workers 8`.
- Sweep 1 rerun result after adversarial fixes: 12/12 complete, wall time
  `102.980476s`.
- Best Sweep 1 Executor 1 baseline for `pbot` comparison is `sr_1_3` /
  `sr_1_4`: `net_pnl = 224.10924304`, `apr_pct = 9.26918044`,
  equity `max_dd = 139.22173474`, `max_dd_pct = 1.37151683`,
  `wins = 8`, `losses = 1`.
- Root `AGENTS.md` now only points GridSim readers to the research workspace
  notes; it does not yet contain the full strategy-principle cleanup.
- Verification passed:
  - `uv run python tests/test_gridsim.py`
  - `uv run python -m compileall research/gridsim tests/test_gridsim.py`
  - `git diff --check`
  - direct SQLite queries against `sweeprun_summary` and
    `sweeprun_executor_summary`
- Completed task:
  - created the first `pbot` executor;
  - correction from user: `pbot` is its own executor, not a DCA bot and not a
    grid-bot variant. It may reuse small code snippets, but it must not depend
    on grid-bot execution semantics such as grid cycling, grid exits, or
    opposite executor behavior;
  - created Sweep 2 using the same BTCUSDT data, date windows, and EMA-cross
    signaler family as Sweep 1, with `opp_executor = false`;
  - reran Sweep 1 and ran Sweep 2;
  - compared Sweep 2 `pbot` results against Sweep 1 Executor 1 using
    `sweeprun_executor_summary`.
- Implementation checkpoint:
  - `pbot` config no longer synthesizes or depends on `[executor.grid]`;
  - `pbot` has independent entry/add/stop/exit execution behavior and does not
    create grid-exit orders;
  - first add is skipped unless the current quote can support a modeled
    break-even-or-better stop after fees/slippage assumptions;
  - pbot stops fill at the modeled stop price in backtests, so a normal
    post-add stop models break-even-or-better behavior; gaps/slippage remain
    the external exception;
  - pbot initial size is capped against the planned entry/add price ladder so
    the full cascade stays within configured `investment`;
  - `pbot` chart/report display is a separate presentation path, not the grid
    overlay path;
  - equity-series drawdown marks longs to executable bid and shorts to
    executable ask, including modeled taker exit costs;
  - Sweep 2 config exists at `workspace/research/gridsim/sweeps/s2.config.toml`;
  - verification passed:
    `uv run python tests/test_gridsim.py`,
    `uv run python -m compileall research/gridsim tests/test_gridsim.py`,
    and `git diff --check`.
- Sweep 2 rerun result after adversarial fixes: 12/12 complete, wall time
  `61.064139s`.
- Best `pbot` run is `sr_2_6`, Q1 2025, `ema_fast = 11`,
  `ema_regime = 200`: `net_pnl = 186.28100901`,
  `apr_pct = 7.70824037`, equity `max_dd = 175.75492479`,
  `max_dd_pct = 1.73173689`, `profit_factor = 2.07016918`,
  `wins = 5`, `losses = 9`, `flats = 10`.
- Aggregate matched comparison across 12 date/EMA rows:
  - Sweep 1 Executor 1 grid: sum `net_pnl = 1069.18`,
    average `max_dd = 172.46`, worst `max_dd = 227.32`;
  - Sweep 2 `pbot`: sum `net_pnl = 430.88`, average `max_dd = 183.17`,
    worst `max_dd = 245.27`;
  - `pbot` beat grid on profit in 4/12 matched rows and on drawdown in 6/12.
- Current result observation: grid Executor 1 remains better overall for this
  controlled comparison. `pbot` v1 is not a better baseline yet, but after the
  stop fix it has more flats instead of post-add losses and improved profit.
  It still needs more entry/exit/risk tuning.
- Next actions if interrupted now:
  - commit and push the current verified worktree if not already done;
  - final response can report that grid beats `pbot` v1 overall and summarize
    the metrics above.

## Result Exploration Design Notes

- Do not think of the future result explorer as only a precomputed OLAP cube.
  The goal is ad hoc analysis over rich sweep JSON, where JSON fields can become
  dimensions/measures on demand.
- Result storage should support both:
  - visual drag/drop exploration that generates SQL dynamically;
  - LLM-driven research loops that query prior results, identify promising
    regions or failure modes, propose remix sweeps, rerun them, and query
    again.
- Keep full JSON artifacts as canonical evidence. Add query/index layers around
  JSON rather than flattening away important context.
- Likely future shape:
  - stable views for common fields such as `ema_fast`, `ema_slow`,
    `ema_regime`, `net_profit`, `max_dd`, and executor-level metrics;
  - tags for grouping/filtering sweep families such as `smoke`, `baseline`,
    `pbot`, `grid`, `risk-test`, `emacross`, and `no-opp`;
  - JSON-path indexing or equivalent for arbitrary fields so custom signalers,
    custom executors, and arbitrary parameter combinations can be queried
    without schema redesign.
- Example target query shape:

```sql
select ema_fast, ema_slow, ema_regime, net_profit, max_dd
from sweeprun_summary
where sweep_id = 1;
```

- Implementation note: SQL views now cover common fields in
  `sweeprun_summary` and `sweeprun_executor_summary`. The broader
  JSON-path/flex/tag design should be settled before expanding beyond common
  fields.

## Decisions

- GridSim is branch-scoped research. Experimental simulator/report code can
  live here until it proves useful.
- Common logic belongs in shared `nuubot/**` code. If GridSim finds a common
  bug or useful small primitive, fix it in this worktree, migrate that patch to
  `main`, then sync back.
- Grid math is shared now. GridSim calls
  `nuubot.executors.grid.GridExecutor`; it does not carry a duplicate
  `grid.py`.
- `GridExecutorConfig.reserve_pct` defaults to `0` so existing main behavior
  stays unchanged. GridSim configs pass `reserve_pct = 5`.
- `research/gridsim` is no longer a nested project. It has no local
  `pyproject.toml`, `uv.lock`, `.venv`, local wiki, local workspace, local
  README, or local AGENTS file.
- GridSim uses the repo-root venv through `uv run` from the repo root.
- GridSim must be structured for sweeps. Simulation computes facts, storage
  saves facts, report/chart read saved facts and render views on demand.
- `run` should not build chart payloads or HTML by default. It should write
  DB rows plus a small summary/debug JSON. `report` should generate the heavy
  `bot_<id>.html` and chart payload only when requested.
- Sweep terms follow the `nuubot` reference:
  - `sweep`: one batch/group/template expansion.
  - `sweeprun`: one concrete parameter set over one symbol/window period.
  - `botrun`: one actual executor lifecycle inside a sweeprun.
- `./gridsim.sh sweep run <id> --workers N` now rebuilds generated sweeprun
  folders from `workspace/research/gridsim/sweeps/s<id>.config.toml`, runs all
  generated sweepruns, and records per-run/total timing in `sweeps.db`.
- `./gridsim.sh sweeprun run <sweep_id> <run_no>` runs one generated config
  from a clean folder for debugging.

## Strategy Direction

- Align research with "best loser wins" style risk control: the goal is not to
  avoid all losses, but to make losses small, bounded, repeatable, and
  survivable while allowing occasional large winners.
- Do not average down or add exposure because a losing trade "should come
  back." Add exposure only after the market confirms the trade.
- Treat flat outcomes as acceptable wins when risk was reduced as planned.
- Evaluate edge over many trades and multiple sweeps, not by one trade or one
  date window.
- Prioritize evidence for max drawdown, worst trade, average loss,
  consecutive losses, expectancy, payoff ratio, profit factor, return skew, and
  time in drawdown alongside net profit and win rate.

## Sweep 1 Notes

- Config: `workspace/research/gridsim/sweeps/s1.config.toml`.
- Purpose: EMA-cross grid parameter expansion over Q1 and Q2 2025 BTCUSDT.
- Grid: `ema_fast = 7, 9, 11`, `ema_regime = 100, 200`, two date windows.
- Output: 12/12 complete under
  `workspace/research/gridsim/sweepruns/sr_1_<n>/`.
- Best run pair: `sr_1_3` / `sr_1_4`, Q1 2025, `ema_fast = 9`,
  `ema_regime = 100/200`, `net_pnl = 44.41397876`,
  `apr_pct = 1.83696655`.
- `ema_regime = 100` vs `200` can change emitted signal counts, but in Sweep 1
  it did not change consumed executor lifecycles or PnL for paired runs.
- Quick ranking query:

```bash
sqlite3 -header -column workspace/research/gridsim/sweeps.db \
  "select run_no, run_id, json_extract(result_json,'$.stats.botruns') as botruns, json_extract(result_json,'$.stats.net_pnl') as net_pnl, json_extract(result_json,'$.stats.net_profit_pct') as net_pct, json_extract(result_json,'$.stats.apr_pct') as apr_pct, json_extract(result_json,'$.timing_seconds') as seconds from sweeprun where sweep_id=1 order by net_pnl desc;"
```

## Current Status

- Source layout is now:

```text
research/
  gridsim/
    executors/
    signalers/
    gridsim.py
    ...
```

- Durable docs live in:
  - `wiki/research/gridsim/index.md`
  - `wiki/research/gridsim/requirements.md`
  - `wiki/research/gridsim/architecture.md`
- Templates live in `workspace/research/gridsim/templates/` as seeds.
- Active bot configs live beside their artifacts as
  `workspace/research/gridsim/bot_<id>/config.toml`.
- Result folders use:

```text
workspace/research/gridsim/bot_<id>/
  config.toml
  bot_<id>.html
  bot_<id>.db
  bot_<id>.json
  playwright/
```

- Report format remains: title, overall summary, per-executor summaries, chart,
  expand/collapse controls, executor table, botruns, configuration, grid
  levels, positions, orders, and fills.
- Report headline wins/losses are by botrun. One `executor_start` to
  `executor_stop` lifecycle is one botrun; internal grid positions remain
  drill-down detail.
- Report charts render two price panels, each with an equity panel, plus one
  volume panel. ECharts auto-scales price axes from rendered candles.
- Report charts now use shared `nuubot.core.chart_settings` defaults, matching
  the main `nuubot2` MT5-outline report look.
- Volume panels use real Binance kline parquet volume from
  `C:\workspace\data\parquet\<SYMBOL>\1s\` when available. Quote-row counts
  are not used as fake volume.
- Chart generation fails loudly when generated OHLC is impossible or outside
  source quote ranges. Do not clamp/filter/smooth bad values; fix the source
  data or calculation.
- EMA-cross uses the standard `nuubot.signalers.emacross.emacross`
  `build_emacross_rows()` and `check()` path. GridSim does not own separate
  EMA-cross math.
- EMA fast/slow lines and bull/bear crossover X markers belong to the EMA-cross
  signaler's chart display and are rendered on each executor price panel. Each
  grid bounds box has a botrun label like
  `#15 Long +34 (5.00%) [3.45%]` at the top.
- Performance and Win/Loss cards now include precomputed Net Profit % and APR.
  Botrun tables and box labels also include botrun-level Net Profit % and APR.
  APR is simple annualization from elapsed duration; HTML and chart JS only
  display precomputed primitives/text.
- Many-level GridSim runs are proven through 41 levels. Equity chart series
  keep realized closed-position cash separately and only retain open position
  state while precomputing the report series.
- `general.opp_executor` controls the opposite-side executor. Missing defaults
  to `false`; `true` creates Executor 2 as an opposite-side grid with no
  separate config. It starts from the same signal as Executor 1 and stops on
  the same primary boundary/run-end timestamp.
- Bot 8 and bot 9 now use the nested GridSim config shape:
  `[signaler] signal_kind = "emacross"` with active params under
  `[signaler.emacross]`, and `[executor] executor_kind = "grid"` with active
  params under `[executor.grid]`. Unused sibling sections such as
  `[executor.trade]` may remain in the file for quick switching, but only the
  active kind is loaded and validated.
- Bot 8 and bot 9 use `opp_executor = true`, `ema_fast = 9`, `ema_slow = 21`,
  `interval_signal = "1h"`, `ema_regime = 200`, `interval_regime = "4h"`,
  `sigdir_pct = 5`, and `oppdir_pct = 10`. Executor 1 follows the closed-bar
  signal side; Executor 2 is generated as the opposite-side grid for proof work
  before parameter tuning.
- Signal timing is explicit: `crossover_bar_ts` is the closed bar where EMA
  crossed, `signal_bar_ts`/`signal_ts` is the next bar open, and executor entry
  requires `entry_ts > signal_ts`.
- Signal-driven grid bounds are per botrun. Upper/lower/levels are recalculated
  from the actual entry quote after the signal; long uses ask, short uses bid.
  Template `grid.entry_price` is only fallback/display for these runs.
- Each `signal_id` is consumed once to start Executor 1, plus Executor 2 when
  `opp_executor = true`. Stale signals while a configured executor set is
  active do not re-enter.
- Bot JSON now stores `signaler_rows[]`, `signals[]`, and both executors'
  lifecycle `events[]` with signal timing fields.
- Research-local `account.py`, `ledger.py`, `position.py`, `order.py`, and
  `fill.py` remain only because `nuubot2` does not yet have canonical shared
  owners for those objects.
- Current legacy `./gridsim.sh run <id>` still does too much in one synchronous path:
  load config, run replay, build chart payload, write JSON/HTML, write SQLite
  rows, and copy the DB. This is acceptable for one-off visual proof but wrong
  for sweep throughput.
- Sweep result layout is now:

```text
workspace/research/gridsim/
  sweeps/s1.config.toml
  sweeps.db
  sweepruns/sr_1_3/
    sr_1_3.config.toml
    sr_1_3.db
    sr_1_3.html
    sr_1_3.json
```
- Target module ownership:

```text
research/gridsim/
  runner.py      # run one concrete config, no files/html
  results.py     # turn RunOutput into stats/botruns/events rows
  storage.py     # SQLite writes/reads
  report.py      # HTML tables from stored data
  chart.py       # chart payload from stored data, report-only
  botmanager.py  # CLI orchestration
  sweep.py       # expand/run/purge sweep rows
  sweeprun.py    # run one generated config from a clean folder
  sweeps.py      # small sweep CLI wrapper
```

- Target command shape:

```powershell
./gridsim.sh run 8
# DB + small summary/debug JSON only

./gridsim.sh report 8
# generate bot_8.html/chart payload only when requested

./gridsim.sh sweep run 1 --workers 8
./gridsim.sh sweep purge 1
./gridsim.sh sweep list
./gridsim.sh sweeprun run 1 7
```

- Target DB concepts:

```text
sweep
sweeprun
botrun
executor
position
order
fill
event
```

- First implementation step should split current `write_result()` into:
  `write_run_result()` for DB + lightweight summary JSON and `write_report()`
  for chart + HTML.

## Active Agents

- None.

## Blockers

- None.

## TODO

- Sweep summary follow-up: quick-start notes and `sweep summary` are now in
  place. Later, consider a normalized sweep-summary table/view and adding
  drawdown metrics to stored summary facts; current summary facts live in
  `sweeprun.result_json`.
- Pyramid executor research: create a new executor based on defensive
  pyramiding. This is not a DCA bot. It must cascade entries only when the
  active setup is already winning. Initial position is small and signal-backed;
  add only to winners at predefined `R` milestones; never average down by
  default. Once the setup is past the first entry and has earned the first
  cascade/add, the planned stop state should make the combined setup breakeven
  or profitable; from that point there should be no modeled chance of losing
  the setup, except for unforeseen slippage or gaps in abnormal/black-swan
  market conditions. That exception must be tracked separately from normal
  modeled strategy loss. Move stops after each add so remaining risk shrinks,
  reaches breakeven, or locks profit; cap risk per setup, total exposure, max
  adds, daily loss, bot drawdown, and consecutive-loss pause. First backtest
  variants should cover risk percent, add spacing, add size,
  fixed/ATR/structure stops, ATR/EMA/swing trailing, max adds,
  signal-flip/time/regime exits, and regime filters.
- Recommended next order: promote confirmed strategy principles from this
  temporary handoff into durable docs, then start the first pyramid bot
  executor, named `pbot`.
- Sweep summaries are now easy to query with `./gridsim.sh sweep summary`;
  use that command to compare future sweeps/runs.
- `pbot` intent: first entry is deliberately small; if the setup wins and
  reaches predefined milestones, add on, then add on again while moving stops
  so the combined setup cannot model a normal loss after the first cascade.
- After `pbot` exists, create a pyramid sweep using the same BTCUSDT data,
  date windows, and EMA-cross signaler family as Sweep 1. Start this sweep with
  `opp_executor = false`; do not include the opposite executor in the first
  pyramid comparison.
- Pyramid sweep comparison question: with the same signaler and same market
  periods, does `pbot` beat the Sweep 1 grid executor side on both profit and
  drawdown? Compare against Sweep 1 Executor 1 rather than the combined
  opposite-executor result.
- Sweep 2 intent: same conditions and data as Sweep 1, with the primary
  difference being grid bot executor versus `pbot` executor.
- Future sweeps should test risk-management effectiveness: reducing drawdown,
  bounding worst trade/consecutive losses, improving payoff/expectancy, and
  maximizing profits without allowing uncontrolled losses.
- Also run controlled signaler/regime sweeps: keep the executor and executor
  settings fixed, then vary signaler, signal parameters, regime filter, or
  market-condition filter to see how entry quality affects profit, drawdown,
  and loss profile.
- Result storage must support LLM-driven exploration, not only visualization:
  query prior sweeps, identify promising regions/failure modes, propose remix
  sweeps, rerun them, and requery results. Keep rich JSON artifacts, but make
  fields discoverable/queryable enough for agents to reason over parameters,
  metrics, tags, regimes, custom signalers, custom executors, and arbitrary
  parameter combinations.

## Resume Order

1. If resuming from this handoff, first check the current diff. Multiple files
   are intentionally changed now: root/research/sweeps AGENTS routing, sweep
   summary code, tests, and this handoff.
2. Use `./gridsim.sh sweep summary 1 --executor 1 --limit 12` for the current
   Sweep 1 Executor 1 baseline.
3. Promote the confirmed strategy principles
   from this handoff into durable docs (`AGENTS.md`, `wiki/project.md`, or a
   focused wiki page) in a separate cleanup pass.
4. Then start `pbot`, the first pyramid executor, as a distinct executor, not
   DCA: one small signal-backed entry, winner-only cascade entries, stop
   movement to breakeven/profit after the first cascade, and separate tracking
   for black-swan slippage/gap risk.
5. Create the first `pbot` sweep with the Sweep 1 EMA-cross signaler/data/date
   windows and `opp_executor = false`, then compare `pbot` to Sweep 1 Executor
   1 on net profit, max drawdown, worst trade, and time in drawdown.

## Files Changed

- `HANDOFF-RESEARCH.md`
- `gridsim.sh`
- `pyproject.toml`
- `uv.lock`
- `nuubot/executors/grid/grid.py`
- `tests/test_grid_executor.py`
- `tests/test_gridsim.py`
- `nuubot/core/chart_settings.py`
- `nuubot/proof.py`
- `research/__init__.py`
- `research/gridsim/**`
- `wiki/index.md`
- `wiki/research/gridsim/**`
- `workspace/research/gridsim/.gitignore`
- `workspace/research/gridsim/templates/**`

## Proof

- `uv lock` resolved root dependency set and added `duckdb`.
- `uv run python tests\test_grid_executor.py` passed.
- `uv run python tests\test_gridsim.py` passed, 9 tests.
- `uv run python tests\test_grid_nautilus_manual_verifier.py` passed.
- `uv run python tests\test_emacross_trade_executor_smoke.py` passed.
- `uv run python tests\test_nautilus_signal_tick_observer.py` passed.
- `bash ./gridsim.sh -f smoke_long_grid.toml` returned `bot_id 10` and
  created `workspace/research/gridsim/bot_10/config.toml`.
- `bash ./gridsim.sh run 10` passed and wrote
  `workspace/research/gridsim/bot_10/bot_10.html`.
- `bash ./gridsim.sh run 8` passed and wrote:
  `workspace/research/gridsim/bot_8/bot_8.html`.
- Bot 8 ran after the APR/Net Profit % update:
  `combined_botruns=46`, `positions=644`, `orders=1702`, `fills=1288`,
  `wins=24`, `losses=22`, `net_pnl=240.79338459`,
  `net_profit_pct=2.40793385`, `apr_pct=2.41953898`.
- Bot 9 is the nested-config parity proof. `bash ./gridsim.sh run 9` passed
  with the same full-year stats as bot 8: `combined_botruns=46`,
  `positions=644`, `orders=1702`, `fills=1288`, `wins=24`, `losses=22`,
  `net_pnl=240.79338459`, `net_profit_pct=2.40793385`,
  `apr_pct=2.41953898`.
- Isolated 41-level full-year Bot 8 config variant completed through report
  generation: `combined_botruns=46`, `positions=7179`, `orders=16152`,
  `fills=14358`, `net_pnl=-409.61711868`, `net_profit_pct=-4.09617119`,
  `apr_pct=-4.11591285`.
- Bot 8 signal/cross check from `bot_8.json`:
  `signaler_rows=4320`, `cross_rows=194`, `signals=100`; crossover X markers
  come from standard rows and signal triangles render on the later signal bar,
  offset away from candle high/low.
- Playwright screenshot refreshed at:
  `workspace/research/gridsim/bot_8/playwright/report_full.png`.
- Visual screenshot check: report is readable, chart is nonblank, y-axis is no
  longer flat, MT5-outline candles render, panel labels are `Executor 1` and
  `Executor 2`, overall and per-executor summaries render, Executor 2
  overlays/fills render, volume is no longer a uniform row-count block, and
  executor table/filter align.
- Artifact check: `workspace/research/gridsim/bot_8/` contains
  `config.toml`, `bot_8.html`, `bot_8.db`, `bot_8.json`, and `playwright/`.
- DB check on copied `bot_8.db` succeeded; it is a full copy of
  `workspace/research/gridsim/gridsim.db` for inspection and includes prior
  research runs.
- `git diff --check` produced only line-ending warnings.
- `uv run python -m py_compile research\gridsim\sweep.py research\gridsim\sweeprun.py research\gridsim\sweeps.py research\gridsim\botmanager.py` passed.
- `bash ./gridsim.sh sweeprun run 1 1` passed after cleanup and wrote
  `workspace/research/gridsim/sweepruns/sr_1_1/` artifacts; timing was about
  `2.28s` in the first successful run.
- `bash ./gridsim.sh sweep run 1 --workers 8` passed with `12` complete
  sweepruns in `5.002795s` total. Per-sweeprun timings were about `2.05s` to
  `2.69s`. `sr_1_3` produced `net_pnl=44.41397876`,
  `net_profit_pct=0.44413979`, `apr_pct=1.83696655`.
- Opened `workspace/research/gridsim/sweepruns/sr_1_3/sr_1_3.html`.

## Next Action

- Add sweep summary/compare output over `sweeps.db` results, then wrap the same
  manager calls from a local TUI.
