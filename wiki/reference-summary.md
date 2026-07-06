# Reference Summary

Feature-level summary from:

- `D:\rust\nuubot`
- `D:\rust\nuubot\wiki`
- `D:\rust\nuutrader6`
- `D:\rust\nuutrader2-web`
- `D:\rust\nuubot_webgui`
- `D:\rust\nautilus`
- `D:\rust\nuutrader9`

## Must Have

- Adopt an existing trading engine/tool. Do not build the engine from scratch.
- Hyperliquid support must cover testnet/paper and later live trading using actual Hyperliquid responses.
- Backtest, paper test, and live behavior must be comparable, with known variance accepted.
- Backtesting must support strategy search across multiple periods and regimes, not one lucky backtest.
- Tool evaluation must be saved: rankings, tests, gaps, blockers, and fallback option.
- Bot concepts must exist even if the adopted engine names them differently:
  - config
  - signaler/indicators
  - executor
  - risk management
- Executors needed:
  - grid hedge executor
  - simple TP/SL/TSL or indicator-exit executor
  - DCA executor
  - pyramid/cascade entry executor
- Grid hedge executor must support:
  - grid upper/lower bounds
  - many grid levels, around `40` as a practical scale
  - initial inventory for sells above starting price
  - buy lower levels and sell upper levels
  - bot exit when upper/lower bound is reached
  - short hedge entry below starting price plus buffer, optionally indicator moderated
  - separate grid and hedge accounts because Hyperliquid has no hedge mode
  - no account running two bots for the same symbol on the same account
- Trading evidence must be durable:
  - orders
  - fills
  - positions
  - fees
  - slippage
  - realized/unrealized PnL
  - raw exchange/simulator evidence where useful
- Live/paper bot operation must support:
  - start
  - stop
  - status
  - freeze or pause if supported by the adopted engine
  - restart/reconcile from existing exchange/account state
  - cleanup audit after stop
- Frontend must support customized Apache ECharts:
  - candlesticks
  - volume
  - indicators
  - grid levels/ranges
  - hedge ranges
  - signal markers
  - executor entry/exit markers
  - PnL and result drilldowns
- UI must be operational and dense, not decorative.
- Contract/data mismatches should fail loudly instead of being hidden by frontend defaults.

## Useful Reference Pieces

- `D:\rust\nuutrader6` is a working engine to replace, but it is more complete and has reusable parts for missing gaps:
  - Hyperliquid account/exchange handling
  - grid/hedge executor logic
  - ledger, order, fill, and position evidence
  - simulator/reconciliation ideas
  - sweep template and result concepts
- `D:\rust\nuubot` is the newer implementation direction relative to `nuutrader6`, but it is less complete.
- `D:\rust\nuutrader2-web` has the more complete frontend feature references:
  - ECharts chart kit
  - historical chart grouping
  - grid/hedge overlays
  - indicator and marker overlays
  - sortable/drilldown result tables
- `D:\rust\nuubot_webgui` is the simplified evolution of `nuutrader2-web` and has useful simpler GUI ideas:
  - sweep create/list/run/detail pages
  - metrics views
  - server-rendered ECharts proof
  - practical FastHTML/MonsterUI operator layout
- `D:\rust\nuubot\nuubot\webgui\sweeps\list.py` is the closest local reference
  for the first thin GUI:
  - ECharts candlestick/volume chart
  - indicators and signal markers
  - entry/exit markers
  - balance/equity pane
  - nested bot/position/order/fill tables
- `D:\rust\nuubot\wiki` is useful as a wiki-content model:
  - project intent
  - object boundaries
  - runtime/backtest/live/sweep flows
  - testing/proof expectations
  - coding and anti-bloat rules
- `D:\rust\nautilus` is an incomplete Nautilus proof/recovery workspace:
  - useful for handoff history
  - useful for shared position/order/fill planning
  - not useful as active source code; the repo was stopped during recovery
- `D:\rust\nuutrader9` is the later incomplete Nautilus proof workspace:
  - useful for `nuubot_setup()` shape
  - useful for TOML config and credentials model ideas
  - useful for Postgres metadata setup
  - useful for direct Hyperliquid `/info` metadata loading
  - useful for Nautilus account balance/position CLI proof
  - useful for initial bot templates
  - not a complete bot/backtest/grid-hedge implementation
- Black101081 Nautilus Web Interface is the best community GUI candidate to
  audit as a possible starting point.
- OctoBot grid mode is a feature reference for grid behavior, not a primary
  codebase.
- Hummingbot Dashboard is excluded as a reusable GUI reference because it is too
  locked to Hummingbot.

## Avoid

- Building a new trading engine.
- Continuing to extend `nuutrader6` as the main path.
- Copying incomplete reference projects wholesale.
- Building a beautiful GUI before trading workflow proof.
- Adding platform layers before they help backtest, paper test, live trading, monitoring, or risk control.
- Hiding backend/tool gaps behind frontend fake data.
- Treating one profitable backtest as proof.
