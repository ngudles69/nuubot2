# Architecture

This page is the routing map for new `nuubot2` files. If a new file does not
have an obvious home from this page, update this page first.

## References

- Use `D:\rust\nuubot` as the structure reference.
- Use `D:\rust\nuutrader6` only as a code and behavior reference.
- Do not copy old wiki pages into this repo. Bring over only confirmed
  `nuubot2` decisions.

## Placement

| Area | Path | Owns | Does not own |
| --- | --- | --- | --- |
| Core | `nuubot/core/` | shared dtypes, config loading, logging helpers, small primitives | bot lifecycle, exchange execution, API routes |
| Server | `nuubot/server/` | process startup, API routes, bot/backtest managers | signal math, executor internals, frontend state |
| Signalers | `nuubot/signalers/<kind>/` | converting market data into entry/exit signals | position accounting, risk limits, order execution |
| Executors | `nuubot/executors/<kind>/` | recording and placing/canceling/closing bot orders and positions | signal generation, global server lifecycle |
| Risk | `nuubot/risk/<profile>/` | risk checks and risk scores used by executors/managers | signal generation, persistence schema ownership |
| Web | `web/` | GUI files | Python runtime logic |
| Workspace | `workspace/` | mutable runtime files, configs, logs, DBs, generated reports | importable package code |

## Package Shape

```text
repo root/
  nuubot/
    botmanager.py
    core/
      config.py
      dtypes.py
      logger.py
    server/
      server.py
      api.py
      botmanager.py
      backtestmanager.py
    signalers/
      emacross/
        emacross.py
    executors/
      trade/
        trade.py
      grid/
        grid.py
      gridhedge/
        gridhedge.py
        grid.py
        hedge.py
      dca/
        dca.py
      cascade/
        cascade.py
    risk/
      moderate/
        risk_mod.py
      conservative/
        risk_con.py
      aggressive/
        risk_agg.py
  web/
  workspace/
    config/
      config.toml
      credentials.toml
      credentials.example.toml
    logs/
    db/
    results/
    templates/
```

Scaffold files may contain only a module docstring while they are pending
construction. The docstring must say what belongs in the file. Do not add fake
logic, pass-through factories, compatibility wrappers, or unused abstractions.

## Bot Model

Use `Bot` for the product/domain object. A bot is the full controller for one
configured run. In Nautilus code this will usually be implemented as a
`Strategy` subclass, but `Strategy` is only the Nautilus framework term.

A bot is composed of:

- `botconfig`: the validated configuration for one bot/backtest/live run.
- `signaler`: decides when a signal exists.
- `executor`: turns the signal into concrete bot behavior.
- `risk`: limits or scores the run before and during execution.

A bot can have a user-facing name. If the user does not provide one, derive the
default from `risk + signaler + executor`, for example:

- `conservative ema cross dca bot`
- `aggressive ema cross gridhedge bot`

Canonical executor kinds are `trade`, `dca`, `grid`, `gridhedge`, `pyramid`,
and `cascade`. Add new executor kinds only when there is a real executor to
place under `nuubot/executors/<kind>/`.

For a bot using the `trade` executor, one bot is one entry and one exit. For a
bot using the `gridhedge` or `grid` executor, one bot is the full executor run;
the internal grid positions are not counted as separate bots in headline
win/loss stats.

## Bot Config

Bot configs are TOML. `_pct` fields are literal percentages: `1.5` means
`1.5%`, not `0.015`.

```toml
[general]
name = "conservative ema cross dca bot"
symbol = "BTCUSDT"
timeframe = "1h"
quotes = "1s"

[signaler]
signal_kind = "emacross"
fast = 9
slow = 21
regime = 200

[risk]
risk_kind = "conservative"
max_dd_pct = 20
max_loss_pct = 10

[executor]
executor_kind = "gridhedge"

[executor.gridhedge]
grid = true
hedge = true

[executor.gridhedge.grid]
investment = 1000
leverage = 1
upper_pct = 5
lower_pct = 3
level = 11

[executor.gridhedge.hedge]
investment = 500
leverage = 2
panic_pct = 1
stop_loss_pct = 0.5
tsl = false
tsl_pct = 0

[backtest]
start = "2025-01-01"
end = "2025-03-31"
```

`[general].name` is editable. If it is omitted, default it from
`[risk].risk_kind`, `[signaler].signal_kind`, and `[executor].executor_kind`.
`[backtest]` is ignored in live mode.

`timeframe` is the signal bar timeframe. `quotes` selects the prepared
Nautilus quote dataset under `C:\workspace\data\nautilus\quotes\<SYMBOL>\<quotes>\`.
For example, `quotes = "1s"` means use synthetic `QuoteTick` data prepared from
1s klines.

## Server Boundary

`nuubot/server/api.py` owns routes and response shape. Route functions validate
transport input, call a manager, and return the standard response envelope.
They should not contain bot execution logic.

`botmanager.py` owns bot control-plane requests such as create, clone, view,
list, delete, start, and stop.

The current CLI entry point is:

```powershell
uv run python -m nuubot.botmanager create -f btc_tradebot.toml
uv run python -m nuubot.botmanager run 1
```

`create` resolves relative template names under `workspace/templates/`, parses
the TOML, derives `[general].name` if omitted, and inserts one row into
`workspace/db/backtest.db` table `bot`. It prints `bot_id <id>`.

`run <bot_id>` currently means backtest run. It loads that bot row from
`backtest.db`, runs the proof runner for the configured executor, stores the
result path/timing back into the row, and writes reports under
`workspace/results/bot_<id>_<symbol>_<start>_<end>/`.

Use `python -m nuubot.botmanager`, not `python nuubot.botmanager`; dotted module
execution needs `-m`.

`backtestmanager.py` owns single-config backtest requests. If the feature grows
into many parameter fanouts, queued experiment batches, or matrix sweeps, add
`sweepmanager.py` then and keep it separate.

## First Build Slice

Build the first real runtime slice with:

- `emacross` as the signaler.
- `trade` as the simple executor baseline.
- `grid` as the first multi-position executor.
- `gridhedge` as the later grid/hedge executor under comparison.
- the current proof report as the verification surface.

The Nautilus bot uses real Nautilus callbacks only:

- `on_bar`: calculate signals from closed signal bars.
- `on_quote_tick`: check for an unused signal and start/stop the active
  executor.
- `on_order_filled`: persist fill/order state.
- `on_position_closed`: persist the closed bot/position and calculate PnL.

For backtests, load prepared quote data selected by `quotes`. The initial
dataset is synthetic `QuoteTick` data derived from 1s klines and stored under
`C:\workspace\data\nautilus\quotes\BTCUSDT\1s\`.

Signals are marked unused when generated. An executor may only consume a signal
from a later execution event: `event.ts_event > signal.ts_event`. A signal
calculated at `01:00:00` must not be actioned at `01:00:00`; the earliest 1s
execution event is `01:00:01`.

Use this slice to smoke out the real boundaries and the real math in order:

1. `emacross` proves signal generation. Bull, bear, and regime signals must be
   consistent, inspectable, and visible on the chart.
2. `trade` proves result correctness with the simplest valid bot: one entry,
   one exit, required stop loss, optional take profit/trailing stop. This gate
   checks counts, win/loss classification, PnL, commission, slippage, Sharpe,
   drawdown, canceled trades, risk obedience, and "only one active bot when the
   config says so". Profitability is secondary here; correctness comes first.
3. the report/result files prove the stats, persistence, and chart display. The
   chart must be readable enough to debug and tune the algorithm, including
   in-sample/out-of-sample review.
4. `grid` proves the multi-position executor path: grid calculation, long/short
   entry direction, boundary exits, fees, and botrun-level win/loss/PnL
   reporting.
   Grid runs must be checked against an independent manual verifier before
   trusting broader backtest results.
5. `gridhedge` adds hedge behavior after plain grid is trusted.

Do not start gridhedge implementation until trade executor results are trusted.
The trade executor is both a test gate and a valid simple bot executor.

The same signaler, executor, risk, and botconfig concepts must work in backtest
and testnet. Do not build separate bot APIs for each mode. Mode-specific
code belongs at the boundary where market data, orders, fills, persistence, and
credentials enter the system.

This structure should make it easy for AI or a developer to add more signalers,
executors, and risk profiles later, then mix and match them through config and
compare the results.

## Workspace

All mutable files belong under `workspace/`.

- `workspace/config/config.toml` is non-secret shared runtime config and may be
  committed.
- `workspace/templates/` stores author-facing bot templates.
- `workspace/config/credentials.toml` is local secret config and must never be
  committed.
- `workspace/config/credentials.example.toml` should be added when the
  credential format is finalized.
- `workspace/logs/`, `workspace/db/`, `workspace/tmp/`, and generated result
  folders are runtime output.

## Current Proof

`nuubot/proof.py` is the temporary working proof. Do not break it while carving
out modules. Move behavior out one piece at a time only after the replacement
has a runnable check.

Current extraction status:

- `signalers/emacross/emacross.py` emits closed-bar signals.
- `executors/trade/trade.py` owns the simple trade entry/exit decision
  math.
- `executors/grid/grid.py` owns plain grid bounds/level/notional planning.
- `server/botmanager.py` stores configured bots in `workspace/db/backtest.db`
  and can run the `trade` and `grid` templates through the proof runner.
- `proof.py` still owns Nautilus bot wiring, grid proof behavior, result
  persistence, and report generation.
- `tests/test_nautilus_signal_tick_observer.py` proves both paths:
  a quote tick at `01:00:01` can see a signal generated by the `01:00:00`
  signal bar, and a 1s execution bar at `01:00:01` can do the same in backtest.
- `tests/test_grid_nautilus_manual_verifier.py` proves the real Nautilus grid
  path against an independent manual ledger for long grids, short grids,
  stale-signal prevention after boundary exits, order cancel/fill shape, fees,
  and closed-position PnL.
- The botmanager grid run path passes `[general].quotes` and `[executor.grid]`
  into the proof runner.
- Trade still needs to be moved onto the finalized quote-tick executor loop.

