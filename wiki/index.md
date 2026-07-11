# Wiki Index

This wiki is the durable intelligence layer for `nuubot2`.

Keep it current. If the project direction, confirmed requirement, or guiding constraint changes, update the relevant wiki page in the same work slice.

## Pages

- [Project](project.md): high-level objective, confirmed requirements, and reference repos.
- [Architecture](architecture.md): canonical file placement, runtime boundaries, bot config shape, and pending construction scaffold rules.
- [Abbreviations](abbreviations.md): approved short names and timestamp suffixes.
- [Evaluation Requirements](eval_requirements.md): categories used to assess candidate tools and identify blockers/build work.
- [Candidate Assessment](candidate_assessment.md): first-pass assessment of candidate engines/tools against the evaluation requirements.
- [GUI Options](gui_options.md): thin GUI path and reusable dashboard/grid references.
- [Charts](charts.md): baseline chart rendering, composed chart_display items,
  and primitive item ownership.
- [Market Data](market_data.md): canonical local data root, Binance raw ZIP archive, Parquet query layout, scripts, and current 1s inventory.
- [kline2parquet](kline2parquet.md): native Binance kline ZIP-to-Parquet utility usage, options, and common commands.
- [kline2quotes](kline2quotes.md): kline Parquet-to-Nautilus synthetic QuoteTick catalog utility usage, options, and common commands.
- [Nautilus](nautilus.md): confirmed Nautilus behavior, quote matching, timing, performance, and engine idiosyncrasies.
- [Nautilus Proof](nautilus_proof.md): installed Nautilus proof, BTC Parquet backtest, exported rows, timings, and ECharts report.
- [Nautilus And Nuubot State Mapping](nautilus_nuubot_mapping.md): comparison of sweeps, botruns, positions, orders, fills, persistence, and stats.
- [Reference Summary](reference-summary.md): feature-level lessons from the old reference projects.
- [GridSim Research](research/gridsim/index.md): grid-bot simulator/analyzer research objective, current report contract, and integration boundary.
  - [GridSim Requirements](research/gridsim/requirements.md)
  - [GridSim Architecture](research/gridsim/architecture.md)
  - [GridSim Botrun Analysis](research/gridsim/botrun_analysis.md)

## Current Rule

This repo is not a copy of the old `nuubot` wiki. Bring over only confirmed guidance that still serves the new project.
