# Handoff

Last updated: 2026-07-06

## Focus

`nuubot2` is a Nautilus proof workspace for validating backtest/runtime shape
before deciding how to split the code into durable modules.

## Current Status

- Overall proof loop works.
- `uv run python -m nuubot.proof` runs BTCUSDT 2025-01-01 to 2025-03-31 from
  `C:\workspace\data\parquet\BTCUSDT\1s\*.parquet`.
- Output is written to:
  - `workspace/results/btcusdt_2025-01-01_2025-03-31/result.json`
  - `workspace/results/btcusdt_2025-01-01_2025-03-31/result.sqlite3`
  - `workspace/results/btcusdt_2025-01-01_2025-03-31/report.html`
  - `workspace/results/btcusdt_2025-01-01_2025-03-31/report_gridbot.html`
  - `workspace/results/btcusdt_2025-01-01_2025-03-31/report_tradebot.html`
- Report pages now have:
  - per-bot chart pages.
  - configurable chart settings payload.
  - MT5-style dark-green candle default.
  - bull/bear signal markers.
  - entry / profitable exit / losing exit markers.
  - step-style equity line.
  - tabs: Bots, Orders, Config.

## Known Issue

Signal/entry timing is too optimistic.

Current proof behavior:

- EMA signal is calculated on a closed 1h bar.
- `TradeBotStrategy.on_bar()` and `GridBotStrategy.on_bar()` can enter on that
  same bar close.

Correct intended behavior:

- Calculate signal from the previous closed bar.
- Enter on the next executable event:
  - next 1h bar open for pure bar backtest, or
  - first 1s/tick event after the signal bar close when lower-timeframe replay
    is available.
- Signals should have a deterministic id and state like `new`, `triggered`,
  `expired`, so repeated `next()` calls cannot trigger the same signal twice.

Do not fix this before discussing the runtime/code split.

## Files Changed Recently

- `nuubot/proof.py`
- `wiki/nautilus_proof.md`
- generated report artifacts under `workspace/results/**`
- proof screenshots under `ss/**`

## Proof

Last proof run:

```powershell
uv run python -m nuubot.proof
```

Latest recorded timing:

```text
wall: 1.1823837s
stored total: 0.386969s
```

Also passed:

```powershell
uv run python -m compileall nuubot
```

## Active Agents

None.

## Blockers

No hard blocker. The next decision is design/code organization, not more proof
patching inside the current large `nuubot/proof.py`.

## Next Action

Discuss how to break up `nuubot/proof.py` before implementing the signal-entry
timing fix.

Likely split points to discuss:

- config / chart settings.
- market data loading and bar aggregation.
- signal generation.
- Nautilus strategy classes.
- output persistence.
- ECharts report rendering.
- proof runner / CLI.
