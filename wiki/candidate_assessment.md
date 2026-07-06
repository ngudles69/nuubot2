# Candidate Assessment

First-pass assessment date: 2026-07-05.

This is not the final selection. It is the starting evaluation record. The build
list is part of the evaluation.

## Local Data Requirement

The selected tool should use `D:\rust\nuubot\workspace\data\**`.

Current useful local data shape:

- source: Binance public data archive.
- layout: `workspace/data/binance/raw/spot/monthly/klines/{SYMBOL}/{INTERVAL}/`.
- symbols include BTCUSDT, ETHUSDT, SOLUSDT, BNBUSDT, DOGEUSDT, LINKUSDT,
  PAXGUSDT, TRUMPUSDT, HYPERUSDT, and local filesystem also currently has
  XRPUSDT.
- intervals include `1m`, `15m`, `1h`, `4h`, `1d`; local filesystem also has
  extra intervals under BTCUSDT such as `1s`, `3m`, and `5m`.

Every candidate needs either direct local CSV/ZIP ingestion or a small data
converter. This is expected and not a blocker by itself.

Sweep terminology for this evaluation:

- sweep: a grouped backtesting job generated from a master config and
  hyperparameter ranges.
- sweeprun: one generated config/backtest inside that sweep.
- candidate tools should either provide this workflow or make it cheap to build
  around their backtest API.

## Summary Matrix

| Candidate | Hyperliquid | Backtest/research | Paper/live parity | Grid hedge fit | GUI/charts | Build cost | Rank |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Nautilus Trader | yes | yes | yes | build | missing GUI | medium | 1 |
| Hummingbot | yes | partial | partial | partial/build | dashboard partial | medium-high | 2 |
| Freqtrade | yes | yes | partial | poor/build | web UI partial | high | 3 |
| Jesse | yes, paid/runtime | yes | partial | build | weak for our needs | high | 4 |
| Lean | missing adapter | yes | build | build | missing | very high | 5 |
| OctoBot | yes | partial | partial | unclear/build | built-in partial | high/unclear | 6 |
| Rust libraries | build | partial/build | build | build | missing | very high | 7 |

## 1. Nautilus Trader

Assessment: best fit.

Why it might work:

- Official Hyperliquid adapter exists with Rust implementation and Python
  bindings.
- Adapter has REST and WebSocket clients, instrument provider, market data
  client, and execution client.
- Hyperliquid testnet is documented.
- Supports Hyperliquid perps, spot, HIP-3 perps, and HIP-4 outcomes.
- Supports required order primitives: limit, market via IOC/slippage, stop,
  take-profit style trigger orders, post-only, reduce-only.
- Backtest and live trading share engine semantics.
- Backtesting supports high-level and low-level APIs.
- External CSV data can be loaded/wrangled into Nautilus data objects and
  cataloged.

What is lacking:

- No built-in GUI/dashboard; upstream says UI dashboards are out of scope.
- No built-in grid hedge executor.
- No ready-made project-specific sweep/evaluation workflow.
- Local Binance data must be converted into Nautilus bars/catalog format.
- Account/symbol collision guard must be ours.
- Multi-bot operator workflow must be ours.

Risks:

- Hyperliquid adapter is capable but still must be proven against our exact
  testnet account/order paths.
- Nautilus has active Rust/Python evolution; API churn is possible.
- High-level backtesting wants Nautilus Parquet catalog; low-level backtesting
  can avoid catalog but is less direct as a live-path prototype.
- One-node-per-process/global-state constraints may affect sweep parallelism.

Need to build if selected:

- Local Binance data converter: `workspace/data` to Nautilus bar/catalog data.
- Simple one-entry-one-exit executor proof.
- Grid hedge executor.
- Optional cascade/pyramid executor.
- Account assignment and account-symbol collision guard.
- Risk layer for grid bounds, drawdown, stop cleanup, and reduce-only safety.
- Hyperliquid testnet smoke proof for real order submit/cancel/status/fills.
- Backtest vs paper variance report.
- Sweep/sweeprun runner around Nautilus backtests.
- Practical GUI/API using our ECharts requirements.

Prototype path:

1. Convert BTCUSDT/SOLUSDT local 1m/1h data into Nautilus bars.
2. Build simple TP/SL executor.
3. Prove backtest result reports orders/fills/positions/fees.
4. Prove Hyperliquid testnet submit/cancel/status.
5. Build grid hedge executor skeleton.

Sources:

- https://nautilustrader.io/docs/latest/integrations/hyperliquid/
- https://nautilustrader.io/docs/latest/concepts/backtesting/
- https://nautilustrader.io/docs/latest/concepts/live/
- https://nautilustrader.io/docs/latest/getting_started/backtest_high_level/
- https://github.com/nautechsystems/nautilus_trader

## 2. Hummingbot

Assessment: strong exchange/executor candidate, weaker research/parity fit than
Nautilus.

Why it might work:

- Hyperliquid spot and perpetual connectors exist.
- API key authentication for Hyperliquid is documented.
- Hummingbot has V2 strategy/controller/executor concepts.
- GridStrike exists and supports long/short grid order placement across a
  range.
- GridStrike supports perpetual connectors and one-way position mode.
- Hummingbot Dashboard exists, but is locked to Hummingbot and is not a reusable
  GUI option for the Nautilus path.

What is lacking:

- GridStrike is not our grid hedge bot.
- Separate grid account + hedge account behavior likely needs custom controller
  or executor work.
- Need proof that backtest, paper, and live paths are close enough for our
  parity requirement.
- Need custom local data ingestion or conversion.
- Dashboard is not our custom ECharts operator surface.
- Evidence/accounting may not line up with our order/fill/position/PnL drilldown
  needs without extensions.

Risks:

- More bot-platform than research engine.
- Adapting the V2 framework may take time before we know if grid hedge fits
  cleanly.
- Hyperliquid connector behavior still needs live/testnet proof for our order
  types and account model.

Need to build if selected:

- Custom grid hedge controller/executor around Hummingbot V2.
- Multi-account grid/hedge binding.
- Account/symbol collision guard.
- Backtest/paper/live parity harness.
- Local Binance data adapter or import flow.
- Custom result persistence and ECharts GUI, unless dashboard is enough for
  prototype.

Sources:

- https://hummingbot.org/exchanges/hyperliquid/
- https://hummingbot.org/dashboard/backtest/
- https://hummingbot.org/blog/strategy-guide-grid-strike/

## 3. Freqtrade

Assessment: good research/backtest tool, poor natural fit for grid hedge.

Why it might work:

- Open-source Python crypto bot.
- Includes backtesting, plotting, money management, and strategy optimization.
- Hyperliquid is documented in exchange-specific notes.
- Hyperliquid stoploss-on-exchange is supported.
- Local data can likely be converted into Freqtrade's expected OHLCV format.

What is lacking:

- Freqtrade assumes the bot owns the account; docs recommend one subaccount per
  bot for unified accounts.
- Hyperliquid market orders are simulated through limit orders with slippage.
- Hyperliquid API historical candles are limited, so local data conversion is
  required for serious backtesting.
- Grid hedge with two accounts and many simultaneous grid levels is not a
  natural Freqtrade shape.
- Separate grid/hedge legs and account collision rules would be mostly ours.
- GUI is useful but not our custom ECharts charting surface.

Risks:

- Could be good for simple executor, DCA, and cascade research, but grid hedge
  may fight the framework.
- The account ownership assumption conflicts with reusing the same account set
  across symbols unless carefully isolated.

Need to build if selected:

- Local data converter to Freqtrade format.
- Custom grid hedge implementation or external coordinator.
- Two-account grid/hedge orchestration outside normal Freqtrade assumptions.
- Account/symbol collision guard.
- Custom evidence export and ECharts GUI.
- Hyperliquid testnet proof for order behavior and stoploss behavior.

Sources:

- https://www.freqtrade.io/en/stable/
- https://www.freqtrade.io/en/stable/exchanges/
- https://docs.ccxt.com/docs/exchanges/hyperliquid

## 4. Jesse

Assessment: viable fallback for strategy research, but known concerns remain.

Why it might work:

- Python crypto framework for backtesting, optimizing, and live trading.
- Pricing page lists Hyperliquid Perpetual support on paid tiers.
- Paid tiers include paper trading and testnet exchanges.
- User already has a runtime license.

What is lacking:

- User already observed the frontend is bad for this project.
- User already observed backtesting seems slow.
- Grid hedge executor must be built.
- Multi-account grid/hedge orchestration must be proven.
- Custom ECharts GUI still needed.
- Paid/runtime boundaries need checking before committing.

Risks:

- Could become another framework fight if backtesting speed is not enough.
- License/runtime limits may shape how many routes/data feeds are usable.
- Not the best fit if we need source-level exchange patches.

Need to build if selected:

- Speed benchmark on local data.
- Simple executor proof.
- Grid hedge executor.
- Account collision guard.
- ECharts GUI or replacement frontend.
- Hyperliquid testnet proof for real order/fill paths.

Sources:

- https://github.com/jesse-ai/jesse
- https://jesse.trade/
- https://jesse.trade/pricing

## 5. Lean

Assessment: mature engine, wrong exchange fit unless we build a lot.

Why it might work:

- Open-source engine for research, backtesting, and live trading.
- Python and C# algorithms are supported.
- Modular engine, brokerage models, fill/fee/slippage models, custom data, and
  local file data are supported.

What is lacking:

- No confirmed Hyperliquid brokerage adapter in the official supported list.
- Hyperliquid data feed, brokerage, account, order mapping, and testnet/live
  path would be ours.
- C# core adds stack cost.
- Custom ECharts GUI still needed.

Risks:

- Building a Hyperliquid adapter and brokerage model is close to engine-building
  work.
- Large platform surface may slow prototype.

Need to build if selected:

- Hyperliquid brokerage plugin.
- Hyperliquid data feed.
- Hyperliquid fill/fee/slippage/margin model.
- Local data importer.
- Grid hedge executor.
- GUI.
- Paper/live reconciliation.

Sources:

- https://www.quantconnect.com/docs/v2/lean-engine/getting-started
- https://www.quantconnect.com/docs/v2/lean-cli/datasets/custom-data
- https://www.lean.io/
- https://www.quantconnect.com/docs/v2/cloud-platform/live-trading/brokerages

## 6. OctoBot

Assessment: interesting user-facing bot platform, unclear fit for custom grid
hedge research.

Why it might work:

- Hyperliquid is officially listed as supported.
- OctoBot has backtesting and optimization.
- Web interface and strategy designer exist.
- Scripting/strategy customization exists.

What is lacking:

- Need proof that custom executor-level behavior can express our grid hedge.
- Need proof of multiple Hyperliquid accounts and account/symbol collision
  control.
- Need local data ingestion proof.
- Need durable evidence/export model proof.
- Custom ECharts requirements likely still require our frontend.

Risks:

- May be easier for manual/no-code operation than for deep custom engine
  integration.
- Could hide too much behavior behind platform abstractions.

Need to build if selected:

- Custom OctoBot strategy/tentacle for grid hedge.
- Multi-account orchestration.
- Local data import/conversion.
- Evidence export.
- Custom ECharts GUI if built-in charts are insufficient.

Sources:

- https://www.octobot.cloud/en/guides/octobot-configuration/exchanges
- https://www.octobot.cloud/en/guides/octobot-supported-exchanges/hyperliquid
- https://www.octobot.cloud/en/guides/octobot-usage/backtesting
- https://github.com/Drakkar-Software/OctoBot

## 7. Rust-Based Libraries

Assessment: not recommended as the primary base because it drifts toward engine
building.

Why it might work:

- Barter is a Rust ecosystem for live, paper, and backtesting systems.
- Barter has Strategy and RiskManager concepts, order management, and
  performance metrics.
- Hyperliquid Rust SDK/backtest crates exist.
- Rust is good for performance-sensitive components.

What is lacking:

- No complete product workflow for this project.
- Hyperliquid adapter composition, data ingestion, persistence, GUI, sweeps, and
  account orchestration would mostly be ours.
- Existing Hyperliquid backtest crates appear minimal rather than full trading
  platforms.

Risks:

- This is the highest risk of recreating `nuutrader6` in Rust.
- More code ownership than the project wants.

Need to build if selected:

- Almost everything above the library layer: adapter wiring, persistence,
  executors, data conversion, sweeps, monitoring, GUI, parity checks.

Sources:

- https://github.com/barter-rs/barter-rs
- https://docs.rs/barter
- https://docs.rs/hyperliquid-backtest
- https://crates.io/crates/hyperliquid-sdk-rs

## Recommendation

### Top 1: Nautilus Trader

Best base. It matches the core requirement: adopt an engine, keep backtest/live
semantics close, patch Hyperliquid adapter/source if needed, and build only the
project-specific missing pieces.

Start here unless prototype proof shows a stone wall.

### Top 2: Hummingbot

Best fallback if Nautilus becomes too heavy or the Hyperliquid adapter blocks.
It already thinks in connectors, controllers, executors, live bots, and grid
execution. The risk is weaker research/backtest control and more custom work to
match our exact grid hedge/account model.

### Top 3: Freqtrade

Best research-oriented fallback for simple/DCA/cascade strategy work. It is not
a natural fit for the two-account grid hedge executor, but it has strong enough
backtesting/optimization and Hyperliquid support to keep as option 3.

## Not Recommended As First Choice

- Jesse: user has license and Hyperliquid support exists, but known frontend and
  backtest-speed concerns make it a fallback, not a first choice.
- Lean: excellent engine, but missing Hyperliquid adapter makes build cost too
  high.
- OctoBot: interesting but unclear fit for deep custom grid hedge/account
  control.
- Rust libraries: too close to building a new engine.

## Prototype Decision Gate

Before fully committing to Nautilus, prove:

1. local Binance data from `D:\rust\nuubot\workspace\data` can become usable
   Nautilus backtest data.
2. simple TP/SL executor can backtest and produce order/fill/position evidence.
3. Hyperliquid testnet can submit/cancel/status real orders with our account
   setup.
4. grid hedge skeleton can express separate grid and hedge accounts.
5. result data can feed a custom ECharts chart.

If any of these hits a stone wall, switch to Hummingbot evaluation using the
same five proof gates.
