@C:\Users\PC\.codex\RTK.md

# Gridsim Agent Guide

Read these before changing direction, architecture, docs, or code:

- `wiki/index.md` - repo map and source-material routing.
- `wiki/requirements.md` - product requirements, scenario classes, staged development, and acceptance rules.
- `wiki/architecture.md` - implementation architecture, data flow, module ownership, and run/rerun model.

Source material for the current requirements:

- `transcripts/kGFLTrLfqmw.txt` - GridAlyzer/Gridilizer optimizer transcript.
- `D:\rust\nuubot2\ss\ss17.jpg` to `ss26.jpg` - temporary copied screenshots for optimizer settings, output tables, grid drawings, and dual-grid placement ideas.
- `D:\rust\nuutrader6\src\nuubot\hcbots\ghbot\` - working GHBot grid and hedge formulas.
- `D:\rust\nuutrader6\src\nuubot\hcbots\ledger\ledger.py` - working order, fill, position, and PnL accounting reference.
- `D:\rust\nuubot2` - target concept source for bot config, signaler, executor, risk, chart display, report, and run proof shape.

Rules:

- Keep `wiki/**` current when requirements or architecture change.
- Use `D:\workspace\data` as this repo's explicit data root unless the user changes it.
- Use DuckDB/Parquet for local OHLCV reads.
- Keep first implementations small and runnable. One command must run or rerun each built slice.
- Do not add options, live trading, Nautilus, or broad framework scaffolding until the staged docs say that slice is active.
