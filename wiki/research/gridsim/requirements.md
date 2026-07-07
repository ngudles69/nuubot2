# Requirements

Objective: build a grid-bot simulator and analyzer that can test whether crypto perp grid configurations can harvest price movement while controlling directional loss.

The simulator is a research tool first. It should make it easy to compare grid settings, grid placements, hedge layers, regime filters, and parameter sweeps on real local Binance data. It is not expected to find a 100% win-rate strategy.

## Goals

- Simulate spot-like/perp-like grid behavior over historical crypto data.
- Compare how parameter changes affect profit, drawdown, liquidation risk, exposure, and trade count.
- Test direction-insensitive or reduced-direction strategies that profit from volatility instead of predicting up/down direction.
- Support interactive chart work: draw or drag grid boxes on candlesticks, infer bot settings, run the simulation, and inspect PnL.
- Preserve enough wiki and run evidence that the repo is understandable months later.
- Reuse `nuubot2` concepts where possible: bot config, signaler, executor, risk, chart display, report, result folder.

## Data Requirements

Use `C:\workspace\data` for this project unless the user changes it.

Confirmed current data:

- 1s BTCUSDT parquet exists at `C:\workspace\data\binance\parquet\spot\monthly\klines\BTCUSDT\1s\`.
- Current 1s schema includes `open_time_us`, `open`, `high`, `low`, `close`, `volume`, `close_time_us`, `quote_volume`, `trade_count`, `taker_buy_base_volume`, and `taker_buy_quote_volume`.
- Prepared Nautilus quote catalogs also exist under `C:\workspace\data\nautilus\quotes\BTCUSDT\`.
- The first larger-window proof uses prepared BTCUSDT 1m quote parquet for `2025-01-01` to `2025-03-31`.

Working rule:

- Use DuckDB over parquet for local reads.
- Treat 1s OHLCV as the first execution proxy. It is not true bid/ask tick data.
- Prepared bid/ask quote parquet is allowed when available and should be preferred for the grid fill path over synthetic OHLCV quotes.
- Higher timeframe candles may be used for charts, indicators, and regime filters.
- The data root, symbol, timeframe, start, and end must be configurable.

## Market And Accounting Requirements

Initial market model:

- Perps first.
- Configurable leverage.
- Account equity gates how much capital can be allocated.
- Leverage scales notional exposure.
- Ignore exchange margin tiers and funding for the first simulator.
- Include liquidation.
- Include fees and slippage on every entry and exit.

Accounting model:

- Use account, ledger, position, order, and fill concepts from the start.
- Account owns equity, capital allocation, leverage settings, and liquidation state.
- Ledger owns positions, orders, fills, fees, slippage, realized PnL, unrealized PnL, and net PnL.
- Executors do not calculate final PnL directly. They create order intent and react to fills; the ledger records the accounting truth.
- Reports must expose account-level, leg-level, position-level, order-level, and fill-level rows.

Default costs:

- Fee: `0.05%` per side.
- Slippage: `0.03%` per side.
- Both must be configurable.

Liquidation requirement:

- A leveraged position must be liquidated when price moves far enough against it to exhaust the configured margin/equity buffer.
- First implementation may use a simple isolated-per-position model.
- Exchange-specific maintenance margin tiers are out of scope until explicitly added.

Capital requirement:

- The simulator cannot allocate more margin/capital than the configured account has.
- Fees and slippage reduce equity.
- Results must show realized PnL, unrealized PnL, net PnL, fees, slippage, drawdown, and liquidation events.

Options:

- Crypto options are a separate research path.
- Do not build options into the first grid simulator.
- Keep options as a later comparison path if grid/hedge mechanics become too complex or if an options structure can simulate the same volatility bet more cleanly.

## Grid Mechanics Requirements

Use `nuutrader6` GHBot as the working behavior reference for formulas, but
execute current grid math through `nuubot.executors.grid.GridExecutor`.

Confirmed GHBot mechanics to preserve or explicitly classify:

- Grid starts from an anchor/starting price.
- Upper/lower bounds can be expressed as percentages from the anchor.
- `levels >= 3`.
- Boundary levels are range edges and do not carry active order units.
- Active levels split investment across `levels - 2`.
- A slippage reserve may reduce deployable investment.
- Long grid entry price is the level buy price; long exit is the paired sell price.
- Short grid entry/exit are the reverse side of the same level concept.
- Exit price must clear round-trip costs.

The simulator must classify trigger behavior:

- Initial seeding: what happens to levels already crossed or near price when the bot starts.
- Subsequent triggers: what happens after the bot is running and price crosses a level.
- Boundary exits: what happens when price reaches the grid upper or lower bound.
- Re-entry: whether a completed level immediately places the next entry again.

Minimum first grid behavior:

- Long grid: buy lower, sell one level higher.
- Short grid: sell higher, buy one level lower.
- Boundary levels act as stop/exit/range edges.
- Each completed cycle records entry, exit, quantity, gross PnL, fees, slippage, and net PnL.
- For signal-driven runs, upper/lower bounds and levels must be recalculated
  from the actual executable entry quote after the signal. The template
  `grid.entry_price` is only a fallback/display anchor before the first entry.

## Scenario Classes

Classify every simulation under one of these families.

1. Single grid
   - One long grid or one short grid.
   - Used to prove level generation, fills, costs, PnL, liquidation, and charts.

2. Period replay grid
   - One grid running over a configured market window.
   - Used to prove historical replay, repeatability, and result output.

3. Grid plus hedge
   - One grid plus one hedge leg.
   - Hedge may have trigger, take-profit, stop-loss, cooldown, size, and leverage.

4. Long grid plus short grid
   - Two grid executors running at the same time.
   - Used to test whether one side can offset the other's directional loss.

5. Placement variants
   - Same bounds.
   - Separated straddle.
   - Light overlap.
   - Asymmetric around an anchor.
   - Moving/re-anchored grid.

6. Sizing variants
   - Equal level size.
   - Larger size near anchor.
   - Larger size near edge.
   - Custom per-level sizing.
   - Inventory/delta-based size reduction.

7. Spacing variants
   - Arithmetic spacing.
   - Log spacing.
   - Volatility-adjusted spacing.
   - Manually edited levels.

8. Regime variants
   - Neutral grid in mean reversion.
   - Directional or asymmetric grid in trend.
   - Pause or reduce size when regime is unclear.
   - Hurst exponent can be one input, not the only regime signal.

## GridAlyzer/Gridilizer Analyzer Extraction

The transcript and screenshots describe a TradingView indicator called GridAlyzer/Gridilizer. It is useful as a fast optimizer, not as the final accounting simulator.

Inputs:

- Lookback bars.
- Grid type.
- Minimum grid lines to test.
- Maximum grid lines to test.
- Taker fee per side.
- Show stats table.
- Show lookback box.
- Show forward grid.
- Forward bars.
- Projection mode.
- Export format: CSV or JSON.

Grid types:

- Neutral: full range, long orders below midpoint, short orders above midpoint.
- Long: buy grid in lower half of range only.
- Short: sell grid in upper half of range only.
- Hedge: long and short orders at every level simultaneously.

Optimizer behavior:

- Select the lookback window.
- Compute range high, range low, range size, and midpoint.
- For each candidate grid count `N`, generate levels across the range.
- Replay close prices bar by bar.
- Count how many times price crosses grid boundaries.
- Estimate net PnL per crossing as:

```text
spacing / 2 - (2 * fee_per_side * price)
```

- Choose the candidate grid count with the highest estimated net profit.
- Report optimal grid count, grid spacing, simulated trades, net PnL, breakeven spacing, and range multiplier.

Important extracted rules:

- Breakeven spacing is the minimum spacing needed to survive round-trip fees.
- If optimal grid count hits the configured minimum, the search range may be too narrow.
- Negative simulated PnL means the market trended enough that no tested grid count survived costs.
- `PnL x range` is useful for cross-asset comparison.
- Keep `max grids * lookback <= 100000` for TradingView script performance.

Forward projection:

- Extend range: continue the exact same historical grid levels forward.
- Re-anchor to price: recenter around current price using the same optimal spacing and count.
- Forward projection draws levels to the right of the current bar in a shaded box.
- Each level is labeled with side and exact price.

Simulator requirement:

- Implement this cheap analyzer as a fast first-pass estimator.
- Also implement full replay optimization later, because close-crossing PnL is not the same as ledger-accurate fills, liquidation, fees, and slippage.

## Interactive Chart Requirements

The app should eventually let the user:

- Load a symbol and market window.
- See candlesticks and volume.
- Draw a grid box over the chart like temporary `D:\rust\nuubot2\ss\ss25.jpg`.
- Drag the top/bottom/time edges of the grid box.
- Infer upper bound, lower bound, anchor, levels, and side from the box.
- Configure levels, sizing, arithmetic/log spacing, fees, slippage, leverage, and account capital.
- Draw two grids around an entry/anchor like temporary `D:\rust\nuubot2\ss\ss26.jpg`.
- Run or rerun the simulation from the chart state.
- See fills, completed cycles, equity, liquidation, active exposure, and PnL directly on the chart.

Chart display should follow the `nuubot2` concept:

- Chart owns baseline candlesticks, volume, axes, crosshair, and readout.
- Signalers, executors, and risk modules return display items.
- Display items are primitive `line`, `marker`, and `box` data.
- Report generation must fail loudly on impossible generated chart data. Do not
  clamp, filter, smooth, or silently replace bad OHLC values.
- The frontend draws those primitives without knowing the internal bot logic.
- Apache ECharts is the first report renderer, matching the `nuubot2` proof report.
- Multi-leg runs must render synchronized subcharts with a shared x-axis and zoom.
- Multi-leg price subcharts must use the same y-axis min/max so leg charts are visually comparable.
- For long+short or grid+hedge runs, each leg should have its own candlestick subchart and its own component-owned display items.
- The first visualization proof renders two candlestick subcharts over the same candles: the top panel decorated by the current grid bot, the lower panel reserved for the second bot or hedge leg.
- Headline summary wins/losses must be by executor botrun, not by internal
  grid position row. Each `executor_start` to `executor_stop` lifecycle is one
  botrun.

## Signaler Timing Requirements

Closed-bar signalers must avoid lookahead:

- `crossover_bar` is the closed bar where the signal condition happened.
- `signal_bar` is the next bar after the crossover bar.
- Signal emission belongs to the signal bar open, after the crossover bar is
  confirmed closed.
- Executor entry may only occur on a later executable quote/tick where
  `entry_ts > signal_ts`.
- One `signal_id` may start only one paired executor lifecycle.

For example, if a 1h EMA crossover happens during the `01:00` bar, the earliest
signal is on the `02:00` signal bar, and the earliest entry is the first
execution quote after that signal timestamp.

## Analyzer And Optimizer Requirements

The analyzer/optimizer must support two modes:

1. Fast estimate
   - GridAlyzer-style close-crossing estimator.
   - Good for quick parameter search and visual hints.

2. Full replay
   - Runs the actual execution model over 1s data.
   - Includes fees, slippage, capital limits, liquidation, order/fill sequence, and portfolio PnL.

Parameters to sweep:

- upper bound;
- lower bound;
- grid count;
- arithmetic/log spacing;
- level sizing curve;
- anchor placement;
- long grid placement;
- short grid placement;
- hedge trigger/TP/SL/cooldown;
- fee;
- slippage;
- leverage;
- account capital;
- regime filter thresholds.

Metrics:

- net PnL;
- EV and EV percent;
- max drawdown;
- liquidation count;
- realized PnL;
- unrealized PnL;
- total fees;
- total slippage;
- trade count;
- completed cycles;
- exposure/net delta;
- capital utilization;
- profit per range;
- robustness across windows.

## Staged Development

Build in this order.

1. Single grid math
   - Generate arithmetic grid levels from anchor, bounds, levels, investment, leverage, fees, and slippage.
   - Prove with a tiny self-check.

2. Single grid over time
   - Replay one grid across a historical period.
   - Record orders, fills, positions, cycles, equity, costs, and liquidation.
   - Produce one result folder.

3. Visualization
   - Render candlesticks, grid boxes, level lines, fills, and equity.
   - Prove two synchronized candlestick subcharts with shared x-axis and shared y-axis before wiring the second bot.
   - Reuse `nuubot2` chart display concepts.

4. Fast analyzer
   - Implement the GridAlyzer-style optimizer.
   - Compare its chosen settings against full replay.

5. Grid plus hedge
   - Add hedge executor after the plain grid is trusted.

6. Long grid plus short grid
   - Run two grids together.
   - Report leg-level and combined PnL/exposure.

7. Placement variants
   - Separated, overlapping, asymmetric, and moving-anchor configurations.

8. Sizing and spacing variants
   - Per-level sizing, arithmetic grid, log grid, and custom levels.

9. Regime filters
   - Hurst, volatility, slope/ADX, anchor distance, volume zone, and drawdown state.
   - Use Hurst as one vote only.

10. Options comparison
   - Separate discussion and simulator path after grid/perp behavior is understood.

## Run And Rerun Requirements

Every implemented stage must have:

- one command to run;
- one command to rerun the same config;
- a checked-in example config;
- a bot folder under `workspace/research/gridsim/bot_<id>/`;
- an editable `config.toml` in that bot folder copied from the seed template;
- `bot_<id>.json` with config, data root, source files, market window, stats, and timings;
- per-executor botrun stats plus overall botrun stats;
- a chart/report artifact when visualization exists;
- enough DB order/fill/position rows to manually audit PnL;
- deterministic run IDs or a clear rerun command.

Future users should be able to come back months later, open the wiki, run one command, and reproduce the same result from the same data window.

## Non-Goals For First Implementation

- Live trading.
- Nautilus dependency.
- Options simulation.
- Funding.
- Exchange margin tiers.
- Real order book replay.
- Perfect bid/ask reconstruction from Binance klines.
- A broad web app before the core replay and result format are trusted.

## Open Questions

- Should combined long+short simulations use one shared equity pool by default, or separate accounts with a combined report?
- Should the first 1s replay use high/low touch logic, close-crossing logic, or synthetic bid/ask quotes as the default fill model?
- What liquidation formula is acceptable while exchange margin tiers are ignored?
- Should initial grid seeding mimic `nuutrader6` GHBot exactly or expose a simpler explicit setting?
- Which symbol and date range should be the first canonical proof run?
