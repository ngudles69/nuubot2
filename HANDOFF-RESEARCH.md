# HANDOFF-RESEARCH.md

Last updated: 2026-07-07

## Focus

- This worktree is `nuubot2-research`.
- Current research lane: grid-bot / GridSim research.
- Keep this lane scoped so other research lanes can live beside it later.

## Persistent Research Layout

- GridSim prototype/source research belongs under `research/gridsim/**`.
- Durable GridSim research docs live under `wiki/research/gridsim/**`.
- Runtime or generated GridSim workspace artifacts live under
  `workspace/research/gridsim/**`.
- Root GridSim command is `./gridsim.sh`.
- `./gridsim.sh` uses templates from `workspace/research/gridsim/templates/`,
  writes results to `workspace/research/gridsim/results/`, and uses
  `workspace/db/research.db`.
- GridSim package defaults match that layout; tests may still use explicit
  prototype fixture paths under `research/gridsim/workspace/templates/`.
- Each result folder should contain exactly one report:
  `report_<run_id>.html`.
- Do not add new GridSim outputs to root `workspace/{config,results,templates}`
  unless the user asks.

## Current Status

- `AGENTS.md` records the worktree handoff rule and GridSim research scope.
- `AGENTS.md` was committed on `nuubot2-research`, merged into `master`, then
  merged back here.
- Both `master` and `nuubot2-research` point at commit `083c390`.
- Layout cleanup moved the durable GridSim note to
  `wiki/research/gridsim/index.md`.
- Tracked GridSim research templates/results moved from root `workspace/**` to
  `workspace/research/gridsim/**`.
- Root `gridsim.sh` now replaces `research/gridsim/gridsim.sh`.
- Direct GridSim defaults now point at `workspace/research/gridsim/**` and
  `workspace/db/research.db`, matching the root script.
- GridSim report writer now emits only `report_<run_id>.html`; the duplicate
  `report_gridbot.html` output was removed.
- `report_<run_id>.html` now reads as a report: title, one-row summary, chart,
  expand/collapse controls, executor table, configuration, grid levels,
  positions, orders, and fills.
- Report tables are filterable and sortable; rows with nested content use a
  first-column chevron.
- Report typography should stay light; use heavier weight only for values that
  need quick scanning.
- Worktree has uncommitted layout and command fixes.

## Objective Snapshot

- `wiki/research/gridsim/index.md` preserves the standalone `D:\rust\gridsim`
  prototype inside `nuubot2` as research material.
- `research/gridsim/**` contains the copied prototype: package code, tests,
  templates, config, local copied wiki, transcript, and proof commands.
- Research objective: test grid-bot replay/analyzer ideas on local crypto data,
  compare grid settings, inspect fills/PnL/chart overlays, and later port only
  useful pieces into canonical `nuubot2` code.

## Active Agents

- None.

## Blockers

- None.

## Files Changed

- `AGENTS.md`
- `HANDOFF-RESEARCH.md`
- `wiki/index.md`
- `wiki/research/gridsim/index.md`
- `research/gridsim/README.md`
- `gridsim.sh`
- `research/gridsim/gridsim/config.py`
- `research/gridsim/gridsim/botmanager.py`
- `research/gridsim/gridsim/report.py`
- `research/gridsim/tests/test_gridsim.py`
- `workspace/research/gridsim/templates/**`
- `workspace/research/gridsim/results/**`

## Proof

- Ran git status/diff/log checks.
- Read `wiki/index.md`, `wiki/research/gridsim/index.md`,
  `research/gridsim/README.md`, and `research/gridsim/wiki/**` overview docs.
- Created smoke config:
  `workspace/research/gridsim/templates/smoke_long_grid.toml`.
- Ran `./gridsim.sh -f smoke_long_grid.toml` -> `bot_id 1`.
- Ran `./gridsim.sh run 1` -> result dir
  `workspace/research/gridsim/results/bot_1_btcusdt_smoke_smoke`.
- Ran `./gridsim.sh -f workspace/research/gridsim/templates/smoke_long_grid.toml`
  -> `bot_id 2`.
- Ran `./gridsim.sh run 2` -> result dir
  `workspace/research/gridsim/results/bot_2_btcusdt_smoke_smoke`.
- Verified DB exists at `workspace/db/research.db`.
- Ran `./gridsim.sh -f smoke_long_grid.toml` -> `bot_id 3`.
- Ran `./gridsim.sh run 3` -> result dir
  `workspace/research/gridsim/results/bot_3_btcusdt_smoke_smoke` with one
  report: `report_bot_3_btcusdt_smoke_smoke.html`.
- Ran `PYTHONPATH=. uv run python tests/test_gridsim.py` from
  `research/gridsim`; 7 tests passed.
- Verified every folder under `workspace/research/gridsim/results/` has exactly
  one `*.html` report.
- Generated smoke report contains the report title, summary/chart sections,
  expand/collapse controls, executor/config/grid/position/order/fill tables,
  table filters, sortable headers, and one `report_<run_id>.html` file.
- Ran `./gridsim.sh -f smoke_long_grid.toml` -> `bot_id 7`.
- Ran `./gridsim.sh run 7` -> result dir
  `workspace/research/gridsim/results/bot_7_btcusdt_smoke_smoke`, one report
  `report_bot_7_btcusdt_smoke_smoke.html`, light font marker, expandable
  chevrons, filterable/sortable tables, and DB at `workspace/db/research.db`.

## Next Action

- Decide whether to commit the staged/source changes and whether to keep or
  delete the generated smoke result folders.
