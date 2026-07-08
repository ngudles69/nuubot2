# HANDOFF-RESEARCH.md

Last updated: 2026-07-08

## Focus

- Worktree: `D:\rust\nuubot2-research`.
- Current lane: GridSim / grid-bot research.
- Keep GridSim research under `research/gridsim/**`,
  `wiki/research/gridsim/**`, and `workspace/research/gridsim/**`.
- Runtime manager DB: `workspace/research/gridsim/gridsim.db`.
- Root command: `./gridsim.sh`.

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
