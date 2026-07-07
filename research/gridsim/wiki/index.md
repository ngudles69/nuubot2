# Wiki Index

This wiki is the copied prototype map for `D:\rust\gridsim`.

## Read First

- [Requirements](requirements.md): objective, scope, scenario classes, analyzer behavior, staged development, and proof requirements.
- [Architecture](architecture.md): data flow, module ownership, execution model, chart model, and run/rerun layout.

## Source Material

- `transcripts/kGFLTrLfqmw.txt`: transcript for the GridAlyzer/Gridilizer optimizer.
- `D:\rust\nuubot2\ss\ss17.jpg`: original `ss1.jpg`.
- `D:\rust\nuubot2\ss\ss18.jpg`: original `ss10.jpg`.
- `D:\rust\nuubot2\ss\ss19.jpg` to `ss24.jpg`: original `ss2.jpg` to `ss7.jpg`.
- `D:\rust\nuubot2\ss\ss25.jpg`: original `ss8.jpg`, drawn grid box over a candlestick chart.
- `D:\rust\nuubot2\ss\ss26.jpg`: original `ss9.jpg`, long and short grid placement around an entry/anchor price.

## Reference Repos

- `D:\rust\nuutrader6`: working GHBot grid/hedge/account/ledger/simulator reference.
- `D:\rust\nuubot2`: concept reference for bot config, signaler, executor, risk, chart display, results, and reports.
- `D:\rust\nuubot`: older sweep/data/report reference when needed.

## Current State

The repo now has the first manual long-grid simulator slice:

- `./gridsim.sh -f btc_long_grid_demo.toml`
- `./gridsim.sh run 1`
- `./gridsim.sh -f btc_q1_2025_grid.toml`
- `./gridsim.sh run 5`
- SQLite DB: `workspace/db/research.db`
- Templates: `workspace/research/gridsim/templates/`
- Reports: `workspace/research/gridsim/results/<run>/report_<run>.html` uses Apache ECharts with two synchronized candlestick subcharts and component-owned `chart_display` overlays.
- Current larger-window proof: `workspace/research/gridsim/results/bot_5_btcusdt_2025-01-01_2025-03-31/report_bot_5_btcusdt_2025-01-01_2025-03-31.html`.
- Current chart-display owners: `gridsim/signalers/manual.py` for signal markers and `gridsim/executors/grid.py` for grid boxes, levels, and fill markers.

In the `nuubot2` research snapshot, generated bot run outputs are intentionally excluded. Rerun the commands above from the repo root to recreate `workspace/db/research.db` and `workspace/research/gridsim/results/**`.

When code is added, every runnable slice must document:

- the command to run it;
- the command to rerun the same config;
- the input data root and market window;
- the output folder layout;
- the result files needed to audit PnL, fills, chart overlays, and config.
