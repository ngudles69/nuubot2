# AGENTS.md

## Guidance

- Read `wiki/index.md` before changing project direction, architecture, or code.
- Treat `wiki/**` as this repo's durable project intelligence and guidance.
- Keep the wiki current when decisions change.
- Handoff files are worktree-specific: `master`/main uses `HANDOFF.md`;
  `nuubot2-research` uses `HANDOFF-RESEARCH.md`.
- Keep grid-bot research changes inside `research/**`,
  `workspace/research/**`, and `wiki/research/gridsim/**` unless the user
  explicitly asks to edit elsewhere.
- For GridSim research workspace notes, read
  `workspace/research/gridsim/AGENTS.md`; sweep intent/results summaries live
  under `workspace/research/gridsim/sweeps/AGENTS.md`.
- Charts and reports are display-only surfaces. Do not put business logic,
  trading logic, signal/grid calculations, PnL/accounting calculations, win/loss
  or profit/loss classification, label-color decisions, or derived runtime state
  in HTML, JavaScript, chart renderers, or report renderers. Compute those in
  the owning simulator, signaler, executor, ledger, or analytics code and pass
  the report/chart only precomputed primitive data, labels, classes/style names,
  and series values to render.
- If shared code such as core or logging must change, keep that change in a
  small standalone commit for early migration to `main`, then merge `main` back
  into the research worktree.
- Do not copy the old `D:\rust\nuubot\wiki` into this repo.
- Use `D:\rust\nuubot\wiki\AGENTS.md` to understand what the old wiki was
  meant to contain: project intent, design decisions, object boundaries, runtime
  flows, coding rules, templates, testing notes, notebooks, logging, and repo
  maps.
- Read the relevant old wiki page when background is needed, then write only the
  confirmed `nuubot2` decision into this repo's wiki.
- Use old repos as references only:
  - `D:\rust\nuubot\wiki` for prior intent.
  - `D:\rust\nuutrader6` for lessons from the bloated implementation.
  - `D:\rust\nuutrader2-web` for frontend reference.
  - `nuubot-webgui` for newer frontend reference.
  - `D:\rust\nautilus` for incomplete Nautilus proof/recovery notes.
  - `D:\rust\nuutrader9` for the later incomplete Nautilus proof workspace.
- The incomplete Nautilus projects are fallback/reference material only. Pull
  useful setup, metadata, account, CLI, schema, template, or proof ideas from
  them when stuck so research does not restart from scratch.
- During requirements intake, answer direct questions and ask clarifying questions. Do not solution or implement until the user says the requirements context is complete.

## Market Data

- Canonical data root is `C:\workspace\data`.
- Do not use `D:\rust\nuubot\workspace\data` or `D:\workspace\data` for new
  data work unless explicitly asked.
- Keep Binance ZIPs as the raw source archive under
  `C:\workspace\data\binance\raw\spot\monthly\klines\<SYMBOL>\<tf>\`.
- Keep queryable files under `C:\workspace\data\parquet\<SYMBOL>\<tf>\`.
- Do not extract and keep Binance CSVs. Convert ZIPs directly to Parquet.
- Use `scripts/kline2parquet.py` for native Binance kline ZIP-to-Parquet
  conversion. It takes explicit input and output folders, recursively scans for
  Binance kline ZIP filenames, and writes files under
  `<output>\<SYMBOL>\<tf>\`. It does not derive one timeframe from another.
  See `wiki/kline2parquet.md`.
- Use `scripts/kline2quotes.py` for kline Parquet-to-Nautilus synthetic
  `QuoteTick` catalog conversion. It takes explicit input and output folders,
  preserves the source timeframe, and fails for symbols without explicit
  Nautilus instrument metadata. See `wiki/kline2quotes.md`.
- Use `scripts\Download-Binance1sKlines.ps1` for historical Binance spot `1s`
  kline downloads and checksum verification.
- Use `scripts\Convert-BinanceKlinesToParquet.ps1` for ZIP-to-Parquet
  conversion only when the PowerShell wrapper is specifically needed. The
  Python converter is the primary implementation.
- Read `wiki/market_data.md` before changing data layout, downloader behavior,
  conversion behavior, symbols, or timeframes.
- Read `wiki/kline2parquet.md` before changing `scripts/kline2parquet.py` or
  its ZIP-to-Parquet workflow.
- Read `wiki/kline2quotes.md` before changing `scripts/kline2quotes.py` or its
  Nautilus quote-catalog workflow.
