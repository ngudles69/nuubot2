# Project

## Objectives

1. Primary: make money via trading outcomes, i.e. `10,000` USDC per month reliably.
2. Secondary: focus time on serious backtesting, running paper/live bots, and monitoring them, not on building engine parts.

## Focus

Do focus on:

- backtesting to find profitable strategies.
- paper testing to ensure robustness.
- live trading to actually make money.
- risk management to prevent loss of money.
- monitoring real bot behavior and trading results.

Do not focus on:

- building trading engines.
- building beautiful GUIs.
- recreating infrastructure that existing tools or libraries already solve.
- adding platform features before they directly help trading outcomes.

## Confirmed Direction

1. This project must not become another 6-month engine-building loop.
2. The target is closer to an MT5-style backtest and execution environment, but for Hyperliquid.
3. The first useful bot family is grid bots with hedging, similar in operator experience and capability to Pionex, 3Commas, or Bitsgap.

## Clarified Requirements

- The `10,000` USDC per month target is an absolute profit target. It may take a few months to reach.
- Paper testing means running against Hyperliquid testnet with actual Hyperliquid responses.
- Paper/live behavior must be close to backtest behavior within allowed variance. Perfect parity is not expected.
- The project must adopt one existing tool or library stack. Building a trading engine from scratch is not an option.
- Building missing parts around the adopted tool is allowed.
- Source-accessible tools are preferred because missing exchange or adapter features can be patched directly.
- GUI work should stay workable and practical. Reuse or adjust community GUI code where it exists instead of building a beautiful GUI from scratch.
- Frontend must be able to show customized Apache ECharts charts.

## Bot Concepts

These are conceptual requirements. The adopted tool may implement or name them
differently.

A bot/runtime is made up of:

- config.
- signaler: a collection of one or more indicators, possibly ensemble-style, that calculates signals which usually control trades.
- executor: the execution arm that places and manages trades.
- risk management: controls when the bot exits, when an executor exits, and how loss is constrained.

A bot has a user-facing name. If the user does not provide one, the default name
comes from its risk profile, signaler, and executor, e.g. `conservative ema
cross dca bot` or `aggressive ema cross gridhedge bot`.

## Backtest Grouping Concepts

- sweep: a grouped backtesting job used to test a bot/config family across
  hyperparameters.
- sweeprun: one generated backtest run inside a sweep.
- sweeps are generated from a master config plus hyperparameter ranges.
- sweeps/sweepruns are research organization and evidence concepts. They are
  not a reason to build a new trading engine.

## Executor Types

- Grid hedge executor: the first major executor target and roughly the main functionality required.
- DCA bot.
- Pyramid or cascade entry bot.
- Simple one-entry one-exit bot using TP, SL, TSL, or indicator-triggered exit. This is the simplest valid executor.

## Grid Hedge Executor Requirements

The grid hedge executor target is Pionex-like:

- define grid upper and lower bounds.
- define around `40` grid levels as an example scale.
- at start, buy enough inventory to support sell levels above the starting price.
- buy as price hits lower levels.
- sell as price hits upper levels.
- exit the bot if upper or lower bound is reached.
- enter a short hedge if price dips below starting price plus buffer, optionally moderated by indicators.

Hyperliquid does not have hedge mode, so hedge behavior uses separate accounts:

- one account runs the grid side.
- another account runs the hedge side.
- multiple grid hedge bots can run for different symbols.
- the same account set can be reused across symbols.
- no account may run two bots for the same symbol on the same account.
- with four accounts, two different BTC grid hedge bots with different settings can run if their account/symbol assignments do not collide.

## How / TODOs

- create a `requirements.md`.
- assess various tools under these categories and rank them.
- test these tools and identify the gaps.
- select one and build a prototype.
- test it.
- build a project plan and see where the issues are.
- save evaluation notes, rankings, test evidence, gaps, and stop reasons so option 2 is ready if option 1 hits a wall.

## Tool Candidates

- Nautilus Trader (front runner).
- Lean.
- Octobot.
- HummingBot.
- Jesse.
- Freqtrade.
- Rust-based libraries.

Python and Rust based tools are acceptable. Other languages are acceptable only
if the tool is strong enough to justify the extra stack cost.

## Known Dealbreakers

These are examples of platform limits that can make a tool unsuitable:

- Bitsgap: grid bot exists, but no hedging and no programmatic bot start based on indicators.
- 3Commas: no hedging for grid bots.
- Jesse: runtime license exists, but frontend looks bad and backtesting seems slow.
- Pionex: cannot start grid bots programmatically.
- MT5: cannot run on Hyperliquid.

## Evaluation Continuity

Even after selecting a starting tool, keep the evaluation record. If deep work
hits a stone wall, use the saved evidence to move to the next-ranked option
without restarting research from zero.

## Historical Market Data

- Canonical local data root: `C:\workspace\data`.
- Keep Binance monthly kline ZIPs as the raw source archive.
- Do not keep extracted CSVs; convert ZIPs directly to Parquet.
- Query layout: `C:\workspace\data\parquet\<SYMBOL>\<tf>\*.parquet`.
- First scope: Binance spot historical `1s` klines for `BTCUSDT`, `ETHUSDT`,
  `BNBUSDT`, `DOGEUSDT`, `LINKUSDT`, `SOLUSDT`, `PAXGUSDT`, `TRUMPUSDT`, and
  `HYPERUSDT`; also convert existing tracked higher timeframes.
- Operational details live in [Market Data](market_data.md).

## References

Existing repos are context, not necessarily the desired path:

- `D:\rust\nuubot`: newer implementation direction relative to `nuutrader6`,
  but less complete.
- `D:\rust\nuubot\wiki`: intended direction and durable design intent.
- `D:\rust\nuutrader6`: working engine to replace. It is bloated, but it has
  more complete usable pieces that can cover missing parts if required.
- `D:\rust\nuutrader2-web`: more complete prior frontend implementation.
- `D:\rust\nuubot_webgui`: simplified evolution of `nuutrader2-web`.
- `D:\rust\nautilus`: incomplete Nautilus proof/recovery workspace. Useful for
  prior planning notes, but not an active implementation source.
- `D:\rust\nuutrader9`: later incomplete Nautilus proof workspace. Useful for
  setup, metadata, account, CLI, config, template, and proof ideas if the new
  path gets stuck.

Do not copy these projects wholesale. Reuse only the parts that help avoid
re-researching a solved local problem.

## Status

Requirements intake is still open. Do not treat this page as the complete product spec yet.
