# HANDOFF-RESEARCH.md

Last updated: 2026-07-07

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
- Executor 2 is live. It is the opposite-side grid, starts from the same signal
  as Executor 1, and stops on the same primary boundary/run-end timestamp.
- Bot 8 now uses the EMA-cross signaler (`fast = 9`, `slow = 21`). Executor 1
  follows the closed-bar signal side; Executor 2 is generated as the
  opposite-side grid for proof work before parameter tuning.
- Signal timing is explicit: `crossover_bar_ts` is the closed bar where EMA
  crossed, `signal_bar_ts`/`signal_ts` is the next bar open, and executor entry
  requires `entry_ts > signal_ts`.
- Signal-driven grid bounds are per botrun. Upper/lower/levels are recalculated
  from the actual entry quote after the signal; long uses ask, short uses bid.
  Template `grid.entry_price` is only fallback/display for these runs.
- Each `signal_id` is consumed once to start the paired Executor 1 / Executor 2
  lifecycle. Stale signals while a pair is active do not re-enter.
- Bot JSON now stores `signals[]` plus both executors' lifecycle `events[]` with
  signal timing fields.
- Research-local `account.py`, `ledger.py`, `position.py`, `order.py`, and
  `fill.py` remain only because `nuubot2` does not yet have canonical shared
  owners for those objects.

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
- Bot 8 stats after per-entry anchoring EMA-cross rerun:
  `combined_botruns=50`, `positions=708`, `orders=1866`, `fills=1416`,
  `wins=25`, `losses=25`, `net_pnl=-428.55696602`.
- Bot 8 signal invariant check passed from `bot_8.json`:
  `signals=91`, `executor_starts=50`, `consumed_signal_ids=25`,
  every consumed signal starts exactly `gridbot` and `bot2`,
  `bad_timing=0`, and `bad_bounds=0`.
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

## Next Action

- Continue GridSim research from the cleaned root-runner layout. If the shared
  `GridExecutorConfig.reserve_pct` change is accepted, migrate that small
  common patch to `main` early so other branches can use the same grid math.
