# Hummingbot AMM Defenses And Grid Hedge Brainstorm

Last updated: 2026-07-07, Asia/Singapore

Status: research and brainstorming only. This is not a final design, wiki
decision, implementation plan, or task tracker.

## Goal

Understand how Hummingbot-style market making, AMM arbitrage, hedging, and LP
rebalancing reduce loss, then test whether those layered defenses can be
adapted to dual-account grid bots.

Specific user idea:

- One account runs a long grid.
- A second account runs a short grid.
- The two grids may be overlapped, separated, offset, widened, or moved around a
  shared anchor.
- The aim is to minimize one-sided loss while still profiting from price motion.
- Candidate controls include moving the anchor, widening grid spacing, changing
  order size, capping inventory, hedging, and regime filtering.

Available local test data:

- 1s simulated tick / quote-style data.
- 1m, 15m, 1h, 4h, 1d bars.
- BTC history back to 2019 or 2017 depending on dataset.
- Screenshot reference: `ss/ss5.jpg`.

## Hummingbot Findings

Correction: Hummingbot is broader than an AMM-only platform. It is an algo
trading and market making framework with CEX, DEX/AMM, arbitrage, hedge, grid,
controller, executor, and CLMM liquidity provision components.

Relevant Hummingbot pieces checked:

- Pure Market Making places bid and ask limit orders around mid price and
  refreshes them on a timer. It includes controls for inventory, price source,
  spreads, transaction costs, and order behavior.
- AMM Arbitrage monitors a spot AMM DEX against another spot CEX or CLOB DEX,
  then executes offsetting buy/sell orders only when expected profitability is
  above `min_profitability` after gas, exchange fees, and slippage buffers.
- Cross-Exchange Market Making places maker-side limit orders on a less liquid
  market and hedges fills on a more liquid taker market. It cancels orders when
  they are no longer profitable and hedges fills immediately because reducing
  market exposure is prioritized over waiting for a better hedge.
- Hedge strategy can run alongside market making. It supports hedging by amount
  or value, with `hedge_ratio`, `hedge_interval`, `min_trade_size`, slippage,
  offsets, leverage, and position mode.
- Inventory Skew targets a base/quote inventory split, adjusts order sizes, and
  can stop placing one side when inventory exceeds allowed range.
- Price Band defines a floor/ceiling. Inside the band, both sides can quote.
  Above ceiling, only sell orders are placed. Below floor, only buy orders are
  placed.
- External Price Source lets a bot anchor to another market or custom price API
  rather than only its local order book.
- Add Transaction Costs adjusts proposed prices for fees so apparent spread is
  not fake profit.
- Avellaneda Market Making computes reservation price and optimal spread from
  order book liquidity, volatility, target inventory, timeframe, and risk
  factor. The reservation price moves away from mid price when inventory is away
  from target.
- Grid Executor builds grid levels between start and end prices. It manages
  open/close orders, activation bounds, state, realized/unrealized PnL, fees,
  and risk controls including stop loss, take profit, time limit, trailing stop,
  max open orders, and position size limits.
- Grid Strike is a V2 controller that places a long or short grid across a price
  range. Each filled order is managed by a Grid Executor with triple-barrier
  controls. It is explicitly framed for trending up, trending down, or
  consolidating markets depending on range, spacing, and side.
- LP Executor for CLMM positions opens liquidity in a configured range, monitors
  whether price is in range, rebalances when price moves out of range, and then
  closes/removes liquidity. This maps well to a moving-anchor grid concept.

## Defense Layers To Borrow

These are the layers most likely to transfer from Hummingbot/AMM/LP behavior to
grid bots:

1. Cost floor
   - Grid spacing must exceed fees, slippage, spread, funding, and execution
     delay.
   - A grid that is profitable before costs but not after costs is fake edge.

2. Inventory skew / delta control
   - Track total long exposure, short exposure, and net delta.
   - Reduce order size or disable the side that worsens inventory imbalance.

3. Price bands / kill bands
   - Inside range: normal grid behavior.
   - Outside range: only exposure-reducing orders, hedge, or exit.

4. External/reference price
   - Anchor to a robust reference price, not only the bot's own local fills.
   - Useful for detecting drift, stale local price, or bad local execution.

5. Immediate hedge layer
   - If a fill creates unacceptable exposure, hedge immediately.
   - Do not wait for a prettier hedge if the exposure itself is the risk.

6. Activation bounds / staged capital
   - Compute all grid levels but only place nearby orders.
   - Keeps capital from being fully exposed during sudden price moves.

7. Per-leg risk exits
   - Each filled grid leg can have take profit, stop loss, time limit, and
     trailing stop.

8. Volatility-adaptive spacing
   - Widen spacing during high volatility.
   - Tighten spacing only when realized volatility and costs justify it.

9. LP-style rebalance / moving anchor
   - Recenter only after threshold breach.
   - Continuous recentering likely creates churn and fee bleed.

10. Regime filter
   - Mean-reversion grid in range/chop.
   - Trend-following grid or reduced opposite exposure in trend.
   - No-trade or reduced-size mode when regime is unclear.

## Math Sanity Checks

Before full backtest, reject bad grid geometries with simple accounting:

```text
gross_cycle_profit = quantity * price_step
net_cycle_profit = gross_cycle_profit - fees - slippage - funding - borrow_cost
```

If `net_cycle_profit <= 0`, the grid should not run.

For dual-account grids:

```text
net_delta(price) = long_grid_position(price)
                 - short_grid_position(price)
                 + explicit_hedge_position(price)
```

Track total mark-to-market PnL:

```text
total_pnl = realized_grid_cycles
          + unrealized_long_grid
          + unrealized_short_grid
          + hedge_pnl
          - fees
          - funding
          - slippage
```

Important expected failure:

- Equal-sized dense grids have one-way drawdown that grows roughly
  quadratically as more levels fill against trend.
- Completed grid-cycle profit grows roughly linearly with number of completed
  cycles.
- This is why naive grids look good in chop and fail in persistent trend.

Reject a configuration if:

- `net_delta(price)` grows too large near range edges.
- edge loss exceeds predeclared account loss budget.
- profit depends on unrealistic zero fees, zero slippage, or immediate perfect
  fills.
- anchor movement would realize losses too frequently.

## Screenshot Scenario Notes

`ss/ss5.jpg` shows several long/short grid geometries around a green anchor
line.

Current interpretation:

1. Full-overlap symmetric long and short grids with same upper/lower bounds
   - Treat as a negative-control test.
   - Likely losing proposition due to fees, duplicated exposure, and both bots
     fighting at the same prices.
   - May survive chop but should degrade in trend.

2. Separated straddle
   - Long grid mostly below anchor.
   - Short grid mostly above anchor.
   - Little or no overlap.
   - Cleaner baseline because bots are not both active at the same prices.

3. Small-overlap straddle
   - Narrow neutral overlap around anchor.
   - Use reduced size inside overlap to avoid churn.
   - Possible benefit: catches small oscillation without fully double-exposing.

4. Asymmetric trend-biased straddle
   - Denser/larger grid in expected trend direction.
   - Wider/smaller opposite grid as hedge or fade layer.
   - Needs regime filter and hard loss cap.

5. Moving-anchor straddle
   - Anchor moves only after threshold breach.
   - Grid spacing may widen during high volatility or trend.
   - Closest analogy is CLMM LP range rebalance.

## Candidate Backtest Scenarios

Start simple. Do not begin with a fully adaptive bot.

1. Negative control: symmetric full-overlap long and short
   - Same upper/lower bounds.
   - Same spacing.
   - Same size.
   - Expectation: loses after fees and trend.

2. Static separated straddle
   - Long grid below anchor.
   - Short grid above anchor.
   - No overlap.
   - Hard exit at outer bounds.

3. Static separated straddle with inventory skew
   - Same as scenario 2.
   - Add net-delta cap and side-size reduction.

4. Small-overlap reduced-center straddle
   - Long and short overlap around anchor only.
   - Orders inside overlap use smaller size.
   - Compare churn and fee bleed against scenario 2.

5. Moving-anchor straddle
   - Recenter only when price exits a rebalance threshold.
   - Test several thresholds.
   - Measure realized loss from recentering.

6. Volatility-adjusted spacing
   - Wider grid in high realized volatility.
   - Narrower grid in low volatility if costs still leave profit.

7. Regime-gated grid
   - Mean-reversion mode in range regime.
   - Trend-following or asymmetric mode in trend regime.
   - Reduced-size/no-trade when random or uncertain.

8. Stress windows
   - Bull trend.
   - Bear trend.
   - Crash/recovery.
   - Low-volatility chop.
   - High-volatility chop.
   - Multi-month sideways range.

## Regime Filter Notes

Hurst exponent can be tested, but should not be trusted alone.

Working interpretation:

- `H < 0.5`: mean-reverting bias.
- `H ~= 0.5`: random walk / unclear.
- `H > 0.5`: trending / persistent bias.

Use Hurst as one vote only. Pair it with:

- realized volatility.
- ADX or slope.
- moving average slope / distance from anchor.
- range compression/expansion.
- current grid drawdown.
- net delta and inventory skew state.

The practical rule should be simple:

```text
range regime: allow mean-reversion straddle
trend regime: shrink opposite side or use trend-side grid
unclear regime: reduce size or pause
```

## Current Recommendation

Most likely to work:

- separated or lightly overlapped straddle.
- strict cost floor.
- net-delta cap.
- staged activation bounds.
- LP-style threshold rebalance.
- regime filter that can reduce size or pause.

Least likely to work:

- symmetric same-bounds long+short grid.
- continuous anchor movement.
- Hurst-only switching.
- dense grids whose spacing is near fees/slippage.
- any config whose edge loss is not known before running.

## Open Question

When saying "long grid" and "short grid", clarify which behavior is intended:

1. Traditional mean-reversion grids:
   - long grid buys lower and sells higher.
   - short grid sells higher and buys lower.

2. Grid Strike / momentum-style grids:
   - long grid adds in an upward trend.
   - short grid adds in a downward trend.
   - each leg has per-position exits.

This choice changes the scenario math and expected failure modes.

## Source Links

Official Hummingbot docs and articles checked:

- Pure Market Making:
  https://hummingbot.org/strategies/v1-strategies/pure-market-making/
- PMM Configs:
  https://hummingbot.org/strategies/v1-strategies/strategy-configs/
- Add Transaction Costs:
  https://hummingbot.org/strategies/v1-strategies/strategy-configs/add-transaction-costs/
- Inventory Skew:
  https://hummingbot.org/strategies/v1-strategies/strategy-configs/inventory-skew/
- Price Band:
  https://hummingbot.org/strategies/v1-strategies/strategy-configs/price-band/
- External Price Source:
  https://hummingbot.org/strategies/v1-strategies/strategy-configs/external-price-source/
- AMM Arbitrage:
  https://hummingbot.org/strategies/v1-strategies/amm-arbitrage/
- Cross-Exchange Market Making:
  https://hummingbot.org/strategies/v1-strategies/cross-exchange-market-making/
- Hedge:
  https://hummingbot.org/strategies/v1-strategies/hedge/
- Avellaneda Market Making:
  https://hummingbot.org/strategies/v1-strategies/avellaneda-market-making/
- Liquidity Mining:
  https://hummingbot.org/strategies/v1-strategies/liquidity-mining/
- Executors overview and LP Executor:
  https://hummingbot.org/strategies/v2-strategies/executors/
- Grid Executor:
  https://hummingbot.org/strategies/v2-strategies/executors/gridexecutor/
- Position Executor:
  https://hummingbot.org/strategies/v2-strategies/executors/positionexecutor/
- Grid Strike guide:
  https://hummingbot.org/blog/strategy-guide-grid-strike/

General regime-filter reference:

- Macrosynergy Hurst overview:
  https://macrosynergy.com/research/detecting-trends-and-mean-reversion-with-the-hurst-exponent/
- Lo modified R/S statistic reference copy:
  https://www.econstor.eu/bitstream/10419/83365/1/618415785.pdf
