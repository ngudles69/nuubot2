# Evaluation Requirements

## Purpose

Use this file to evaluate candidate tools before choosing one.

The goal is not to find a perfect tool. No single solution has everything. The
goal is to choose the best base engine/tool, identify its blockers, and record
the exact missing pieces we would need to build around it.

## Evaluation Output Per Candidate

For each candidate, save:

- candidate name and version/source checked.
- language and stack cost.
- license/source access.
- category assessment: `yes`, `partial`, `missing`, or `unknown`.
- blocker status for each missing/partial item: `blocker`, `patchable`, or `acceptable gap`.
- evidence: docs, source paths, tests, issues, or prototype notes.
- build list: what must be built if this candidate is selected.
- stop reason if rejected.
- fallback rank if not selected.

The build list is part of the evaluation. Do not defer it to a later project
plan.

## Candidate List

- Nautilus Trader (front runner).
- Lean.
- Octobot.
- HummingBot.
- Jesse.
- Freqtrade.
- Rust-based libraries.
- Other languages only if the tool is strong enough to justify the stack cost.

## Hard Constraints

- Must adopt an existing trading engine/tool or library stack.
- Building a trading engine from scratch is not an option.
- Building missing parts around the selected tool is allowed.
- Source-accessible tools are preferred because missing exchange/adaptor features can be patched.
- The chosen path must focus on backtesting, paper testing, live trading, monitoring, and risk control.

## Category 1: Hyperliquid Support

Must assess:

- Hyperliquid mainnet support.
- Hyperliquid testnet support.
- real API response handling, not mocked-only behavior.
- market data support: candles, BBO/order book where needed.
- order submit/cancel/modify support.
- reduce-only orders.
- trigger orders for TP/SL where available.
- multiple Hyperliquid accounts.
- account-level separation for grid vs hedge because Hyperliquid has no hedge mode.
- raw exchange response access for audit/debug.

Blocker examples:

- cannot run on Hyperliquid.
- cannot paper test against Hyperliquid testnet.
- cannot programmatically submit/cancel the required order types.
- cannot manage multiple accounts or account-symbol collision rules.

## Category 2: Backtesting And Research

Must assess:

- historical backtest support.
- parameter sweeps or optimization.
- sweep/sweeprun workflow: a sweep groups generated backtests, and each
  sweeprun is one generated config/run from a master config plus
  hyperparameters.
- multi-period testing: in-sample, validation, out-of-sample.
- multi-regime testing: bull, bear, chop, trend, mixed.
- useful metrics: PnL, return, drawdown, win/loss, profit factor, EV, fees, slippage.
- speed good enough for strategy search.
- reproducible artifacts and saved results.
- ability to compare candidates and preserve evaluation evidence.

Blocker examples:

- backtests are too slow for practical strategy search.
- cannot run parameter sweeps.
- cannot account for fees/slippage enough to compare with paper/live.

## Category 3: Paper/Live Parity

Must assess:

- same or near-same strategy path for backtest, paper, and live.
- paper testing against Hyperliquid testnet.
- live trading path for Hyperliquid.
- variance tracking between backtest and paper/live.
- reconciliation from exchange/account state.
- restart behavior after process crash or stop.

Blocker examples:

- backtest uses logic that cannot run live.
- paper/live cannot reconcile actual exchange state.
- no practical way to explain variance between backtest and paper/live.

## Category 4: Bot Concepts

Must assess whether the tool can express these concepts, even if names differ:

- config.
- signaler: one or more indicators, possibly ensemble-style.
- executor: the trade execution arm.
- risk management: controls bot exit, executor exit, exposure, and loss.

Must support or be buildable:

- programmatic bot start based on signaler/indicator state.
- multiple bot instances.
- multiple symbols.
- multiple account assignments.
- clear separation between signal generation, execution, and risk.

Blocker examples:

- only manual bot start.
- no programmable strategy/executor layer.
- bot state cannot be isolated per symbol/account.

## Category 5: Executor Types

Must assess:

- simple one-entry one-exit executor using TP, SL, TSL, or indicator-triggered exit.
- grid hedge executor.
- DCA executor.
- pyramid/cascade entry executor.

The simple executor is the smallest valid proof. The grid hedge executor is the
main required executor.

## Category 6: Grid Hedge Executor

Must assess whether the tool has, supports, or can be extended to build:

- grid upper/lower bounds.
- many grid levels, around `40` as a practical scale.
- initial inventory to support sell levels above starting price.
- buy as price hits lower levels.
- sell as price hits upper levels.
- bot exit when upper or lower bound is reached.
- short hedge entry when price dips below starting price plus buffer.
- optional indicator moderation for hedge entry.
- separate grid account and hedge account.
- multiple grid hedge bots across symbols.
- same account set reused across symbols.
- no account running two bots for the same symbol on the same account.
- multiple same-symbol bots only when account assignments do not collide.

Blocker examples:

- grid bots cannot hedge.
- grid bots cannot be started programmatically.
- no way to model grid and hedge as separate account legs.
- no way to enforce account/symbol collision rules.

## Category 7: Risk And Capital Protection

Must assess:

- bot-wide upper/lower bound exit.
- max drawdown controls.
- exposure sizing.
- leverage controls.
- per-account risk isolation.
- stop cleanup: cancel open orders and close residual positions when required.
- dirty-state audit after stop.
- prevention of accidental position flips from reduce-only exits.

Blocker examples:

- cannot force bot exit on risk/bound conditions.
- cannot safely stop/clean up orders and positions.
- no way to constrain account/symbol exposure.

## Category 8: Evidence And Accounting

Must assess:

- persistent positions.
- persistent orders.
- persistent fills.
- fees and slippage.
- realized and unrealized PnL.
- raw exchange/simulator evidence where useful.
- audit trail for decisions, submissions, cancels, fills, and stop cleanup.
- result summaries for backtest/sweep/paper/live comparison.

Blocker examples:

- cannot inspect actual fills/orders.
- PnL ignores important execution costs.
- no durable evidence for why a bot traded or stopped.

## Category 9: Operations And Monitoring

Must assess:

- start bot.
- stop bot.
- status.
- freeze/pause if available or buildable.
- run multiple bots.
- run multiple symbols.
- run multiple accounts.
- restart and recovery.
- logs/events.
- CLI/API/operator controls.
- paper/live monitoring.

Blocker examples:

- cannot programmatically start/stop bots.
- cannot monitor active bots clearly.
- cannot recover/reconcile after restart.

## Category 10: Frontend And Charts

Must assess:

- workable GUI exists or can be built cheaply.
- custom Apache ECharts can be shown.
- candlestick and volume chart.
- indicator overlays.
- grid levels and grid range overlays.
- hedge range overlays.
- signal markers.
- executor entry/exit markers.
- PnL/result drilldowns.
- dense operator tables for bots, orders, fills, positions, and sweeps.
- visible contract/data mismatch errors instead of fake frontend data.

Blocker examples:

- no practical way to show custom ECharts.
- frontend hides missing backend/tool data.
- GUI work would become the main project instead of trading work.

## Category 11: Build Cost

For each candidate, list what we would need to build if selected:

- Hyperliquid adapter changes.
- missing order type support.
- account model changes.
- grid hedge executor.
- risk controls.
- backtest/sweep harness.
- paper/live parity checks.
- persistence/evidence gaps.
- monitoring/API/CLI gaps.
- frontend/chart gaps.

Assess each build item:

- required for prototype.
- required before paper test.
- required before live trading.
- nice-to-have.
- not needed.

## Current Known Dealbreakers

- Bitsgap: grid bot exists, but no hedging and no programmatic bot start based on indicators.
- 3Commas: no hedging for grid bots.
- Jesse: runtime license exists, but frontend looks bad and backtesting seems slow.
- Pionex: cannot start grid bots programmatically.
- MT5: cannot run on Hyperliquid.

## Selection Rule

Choose the candidate with the best mix of:

- fewest hard blockers.
- strongest Hyperliquid path.
- strongest backtest/paper/live parity.
- lowest missing-build cost for grid hedge executor.
- enough source access to patch missing parts.
- practical monitoring and charting path.

Keep option 2 ready. If the selected candidate hits a stone wall, use the saved
evaluation to switch without restarting research.
