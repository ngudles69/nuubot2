# Handoff

Last updated: 2026-07-10

## Focus

`nuubot2` is a Nautilus proof workspace for validating backtest/runtime shape
before deciding how to split the code into durable modules.

Research-specific GridSim / `pbot` session state lives in
`HANDOFF-RESEARCH.md`; keep this root handoff focused on the root Nautilus
proof lane.

Latest GridSim executor adversarial audit gaps are captured in
`HANDOFF-RESEARCH.md` under "Adversarial Executor Audit Gaps". The high-risk
items are stop-gap fill realism, bid/ask equity drawdown, tradebot
`min_notional` sizing, pbot crossed add levels, and grid float exact-touch
comparisons.

Latest GridSim extension work is also captured in `HANDOFF-RESEARCH.md`:
extensible signaler contracts, arbitrary extra signal/payload requirements,
the `momregime` research signaler, and the separate experimental `pyramidbot`
family.

## Current Status

- Overall proof loop works.
- `uv run python -m nuubot.proof` runs BTCUSDT 2025-01-01 to 2025-03-31 from
  `C:\workspace\data\parquet\BTCUSDT\1s\*.parquet`.
- First structure smoke path is partially built:
  - `nuubot/signalers/emacross/emacross.py` owns EMA signal rows.
  - `nuubot/executors/trade/trade.py` owns simple trade executor decision math.
  - `nuubot/executors/grid/grid.py` owns plain grid bounds/levels/notional
    planning.
  - `nuubot/server/botmanager.py` creates bot rows in
    `workspace/db/backtest.db` and runs configured backtest bots.
  - `workspace/templates/btc_tradebot.toml` is the first bot template.
  - `workspace/templates/btc_gridbot.toml` is the first plain grid template.
  - TradeBot consumes delayed executable signals, not same-bar raw signals.
  - pending TradeBot entries are canceled on stop and do not count as bots.
  - GridBot consumes closed-bar signals from `on_bar` and executes from
    `on_quote_tick` only after `tick.ts_event > signal.ts_event`.
  - GridBot supports long and short grids. Boundary breaches cancel resting
    grid orders and market-close open grid positions. The final quote tick also
    closes any still-active grid so reported PnL does not ignore open exposure.
    A later valid signal can start a new grid.
- Output is written to:
  - `workspace/results/btcusdt_2025-01-01_2025-03-31/result.json`
  - `workspace/results/btcusdt_2025-01-01_2025-03-31/result.sqlite3`
  - `workspace/results/btcusdt_2025-01-01_2025-03-31/report.html`
  - `workspace/results/btcusdt_2025-01-01_2025-03-31/report_gridbot.html`
  - `workspace/results/btcusdt_2025-01-01_2025-03-31/report_tradebot.html`
- Bot manager proof output is written to:
  - `workspace/results/bot_1_btcusdt_2025-01-01_2025-03-31/`
  - `workspace/results/bot_3_btcusdt_2025-01-01_2025-03-31/`
- Single-bot run directories write one HTML file only: `report.html`.
  Combined proof runs may still write `report_<bot>.html` files.
- Report pages now have:
  - one chart page for single-bot runs.
  - configurable chart settings payload.
  - MT5-style dark-green candle default.
  - chart baseline always drawn first: OHLCV, candles, volume, axes, crosshair,
    and readout.
  - flat per-bot `chart_display` primitive lists documented in
    `wiki/charts.md`.
  - signaler-owned raw EMA cross dots composed into `chart_display`.
  - executor-owned accepted signal arrows, entries, exits, boxes, and lines
    composed into `chart_display`.
  - frontend report code draws baseline, then loops every `chart_display` item.
    It does not care whether an item came from signaler, executor, or later
    risk.
  - entry / profitable exit / losing exit markers.
  - generic dashed overlay primitives for boxes and lines.
  - GridBot long/short dashed boxes and level lines.
  - TradeBot TP/SL dashed boxes and entry dashed lines.
  - GridBot overlays are drawn from explicit `executor_start` /
    `executor_stop` lifecycle events, not inferred from orders.
  - headline wins/losses and win rate are by botrun; position W/L remains
    secondary detail.
  - summary cards are Info, Statistics, Performance, Win/Loss, Wins, Losses,
    Long, Short, Drawdown.
  - Statistics shows botruns, positions, orders, fills, and cancellations.
  - Performance shows net profit, gross profit, gross loss, expected value,
    profit factor, Sharpe ratio, and recovery factor by botrun.
  - Win/Loss shows win percentage, loss percentage, counts, flats, and payoff
    ratio.
  - Wins/Losses show distribution and streaks by botrun.
  - Long/Short show side-specific count, win rate, net profit, average profit,
    max drawdown, profit factor, and Sharpe ratio.
  - Drawdown shows max drawdown, max drawdown percent, total drawdown, average
    drawdown, and longest drawdown streak.
  - step-style equity line.
  - tabs: Bots, Orders, Config.

- Candle timestamp standard:
  - `open_time_us` is candle identity and chart x-axis.
  - `close_time_us` is the candle close timestamp.
  - `event_ts_us` is closed-candle delivery time for the bot/backtest adapter.
  - Signal candle data loads from configured candle timeframe folders, for
    example `1h` plus separate `4h`; `1s` is for prepared quote ticks.

## Known Issue

- TradeBot still uses the bar proof loop. Move it onto the finalized
  `on_bar` + `on_quote_tick` loop before comparing it apples-to-apples with
  GridBot quote execution.

## Files Changed Recently

- `nuubot/proof.py`
- `nuubot/signalers/emacross/emacross.py`
- `nuubot/executors/trade/trade.py`
- `nuubot/executors/grid/grid.py`
- `tests/test_grid_executor.py`
- `tests/test_grid_nautilus_manual_verifier.py`
- `tests/test_emacross_trade_executor_smoke.py`
- `tests/test_botmanager_create.py`
- `tests/test_proof_stats.py`
- `wiki/charts.md`
- `wiki/index.md`
- `wiki/nautilus_proof.md`
- `wiki/architecture.md`
- `wiki/nautilus.md`
- generated report artifacts under `workspace/results/**`
- proof screenshots under `ss/**`

## Proof

Last proof run:

```powershell
uv run python -m nuubot.proof
```

Latest recorded timing:

```text
bot_3 grid 1s quote catalog total: 41.066965s
bot_3 grid botruns: 18, wins 11, losses 7, net_pnl 0.13201181
bot_1 trade 1h bar proof total: 0.175482s
bot_1 trade botruns: 45, wins 14, losses 31, net_pnl -1.13641342
```

Also passed:

```powershell
uv run python -m nuubot.botmanager create -f btc_tradebot.toml
uv run python -m nuubot.botmanager run 1
uv run python -m nuubot.botmanager create -f btc_gridbot.toml
uv run python -m nuubot.botmanager run 3
uv run python tests/test_emacross_trade_executor_smoke.py
uv run python tests/test_grid_executor.py
uv run python tests/test_grid_nautilus_manual_verifier.py
uv run python tests/test_proof_stats.py
uv run python -m py_compile nuubot/proof.py tests/test_proof_stats.py
Get-ChildItem tests -Filter 'test_*.py' | Sort-Object Name | ForEach-Object { uv run python $_.FullName }
```

## Active Agents

None.

## Blockers

No hard blocker. Plain GridBot has a deterministic Nautilus/manual verifier and
the botmanager grid path uses the configured Nautilus quote catalog.

## Next Action

Move TradeBot onto the same prepared quote-catalog execution path, then compare
TradeBot and GridBot over the same quote feed.
