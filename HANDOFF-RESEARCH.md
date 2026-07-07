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

- Report format remains: title, summary cards, chart, expand/collapse
  controls, executor table, configuration, grid levels, positions, orders, and
  fills.
- Report charts render two price panels, each with an equity panel, plus one
  volume panel. ECharts auto-scales price axes from rendered candles.
- Report charts now use shared `nuubot.core.chart_settings` defaults, matching
  the main `nuubot2` MT5-outline report look.
- Volume panels use real Binance kline parquet volume from
  `C:\workspace\data\parquet\<SYMBOL>\1s\` when available. Quote-row counts
  are not used as fake volume.
- Executor 2 is live. It is the opposite-side grid, starts from the same signal
  as Executor 1, and stops on the same primary boundary/run-end timestamp.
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
- `uv run python tests\test_gridsim.py` passed, 8 tests.
- `uv run python tests\test_grid_nautilus_manual_verifier.py` passed.
- `bash ./gridsim.sh -f smoke_long_grid.toml` returned `bot_id 10` and
  created `workspace/research/gridsim/bot_10/config.toml`.
- `bash ./gridsim.sh run 10` passed and wrote
  `workspace/research/gridsim/bot_10/bot_10.html`.
- `bash ./gridsim.sh run 8` passed and wrote:
  `workspace/research/gridsim/bot_8/bot_8.html`.
- Bot 8 stats after rerun:
  `positions=23`, `orders=64`, `fills=46`, `net_pnl=-25.15654023`.
- Playwright screenshot refreshed at:
  `workspace/research/gridsim/bot_8/playwright/report_full.png`.
- Visual screenshot check: report is readable, chart is nonblank, y-axis is no
  longer flat, MT5-outline candles render, panel labels are `Executor 1` and
  `Executor 2`, Executor 2 overlays/fills render, volume is no longer a
  uniform row-count block, and executor table/filter align.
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
