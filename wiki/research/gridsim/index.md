# GridSim Research

Purpose: preserve the standalone `D:\rust\gridsim` prototype inside `nuubot2` as research material before deciding how much of it becomes canonical `nuubot2` code.

This research exists because GridSim and `nuubot2` now share the same direction:

- grid bot replay over local historical crypto data;
- account, ledger, position, order, and fill accounting;
- signaler-owned and executor-owned `chart_display` primitives;
- Apache ECharts reports with synchronized candlestick subcharts;
- research result snapshots under `workspace/research/gridsim/results`;
- research templates under `workspace/research/gridsim/templates`;
- prepared quote parquet as a replay source.

The copied prototype lives under:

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
- results: `workspace/research/gridsim/results/`
- DB: `workspace/db/research.db`

Each run writes one report file, `report_<run_id>.html`. The report layout is:

- report title with run id, risk, signaler, executor, symbol, window, and duration;
- one-row summary card;
- ECharts chart;
- expandable executor table;
- nested configuration, grid levels, positions, orders, and fills tables.

Every report table is filterable and sortable. Rows with nested content use a
first-column chevron. Report typography should stay light, with heavier weight
reserved only for values that need quick scanning.

Use it as a reference snapshot, not as production code. The current production path remains the normal `nuubot2` package layout under `nuubot/**`.

Copied screenshots are temporary and live in the repo-root `ss/` folder as `ss17.jpg` through `ss26.jpg`.

## Current Prototype Proof

The standalone prototype proved:

```powershell
./gridsim.sh -f btc_q1_2025_grid.toml
./gridsim.sh run 5
```

It generated a Q1 2025 BTCUSDT report with:

- prepared 1m Nautilus quote parquet replay;
- 2 synchronized price panels;
- shared x-axis and shared y-axis min/max;
- top panel decorated by the grid executor;
- second panel reserved for the next executor or hedge leg;
- one `report_<run_id>.html` file.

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

## Next Step

After the current `nuubot2` checkpoint is committed, create a worktree from that commit and port only the useful research pieces into canonical modules.
