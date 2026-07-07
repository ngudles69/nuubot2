# Nautilus And Nuubot State Mapping

## Purpose

Compare current `nuubot` sweep/bot evidence with Nautilus state so we know what
must be mapped, persisted, or built.

## `nuubot` Shape

Current `nuubot` uses this research hierarchy:

```text
sweep -> sweeprun -> botrun -> account -> position -> order -> fill
```

Confirmed local facts:

- `sweep` is the hyperparameter package.
- `sweeprun` is one generated config over one market/window period.
- `botrun` is one actual bot start/stop episode inside a sweeprun.
- A sweeprun may have zero botruns. Zero-trade runs are still evidence.
- Sweep DBs persist `sweep`, `sweeprun`, `botrun`, `account`, `event`,
  `position`, `order`, and `fill` rows.
- Detail persistence can be skipped for speed with `[sweep].savedb = false`;
  then only sweep/sweeprun status/result rows are saved.
- Charting reads persisted candles, signal events, positions, orders, fills,
  botruns, and the persisted equity curve.

Current row ownership:

- `PositionRow` has `sweep_id`, `sweeprun_id`, `bot_id`, `botrun_id`,
  `acct_id`, symbol, status, side, size, prices, cash, fees, PnL, timestamps,
  and exit reason.
- `OrderRow` has Hyperliquid ids, parent ids, submitted intent fields, status,
  fill rollup, fee, timestamps, raw JSON, and error text.
- `FillRow` has Hyperliquid ids, parent ids, side, price, size, fee,
  closed PnL, timestamp, and raw JSON.

Important caveat:

- `nuubot.account.TradeLedger` is currently an in-memory object graph unless a
  caller saves it through the newer row writer path.
- The useful future shape is the row model plus chart/report readers, not the
  in-memory classes by themselves.

## Nautilus Shape

Nautilus has:

- `Trader` / `Strategy` / `strategy_id`.
- `Cache` containing orders, positions, accounts, instruments, market data, and
  custom data.
- order factory methods that accept explicit `client_order_id` and `tags`.
- `submit_order(order, position_id=...)` and
  `submit_order_list(order_list, position_id=...)`.
- order state statuses such as initialized, submitted, accepted, partially
  filled, filled, canceled, rejected, expired, and denied.
- positions created on fills, not on intent.
- `NETTING` OMS: first fill opens one position per instrument.
- `HEDGING` OMS: first fill opens a new position for a new `position_id`.
- reports for orders, order fills, individual fills, positions, and accounts.
- backtest result stats: PnL, returns, and general stats.
- optional cache database persistence for restart/recovery and history.

## Question Answers

### 1. Can We Tell Which Bot Owns A Position/Order/Fill?

In `nuubot`: yes. The row model stores `sweep_id`, `sweeprun_id`, `bot_id`,
`botrun_id`, and `acct_id` on positions/orders/fills.

In Nautilus: partly native. Orders, fills, and positions expose `strategy_id`,
`trader_id`, `account_id`, and position/order ids. That can identify the
Nautilus strategy instance, but not our full bot hierarchy by itself.

Required mapping:

- encode or map `bot_id` / `botrun_id` to Nautilus `strategy_id` or bot
  config.
- persist a local run manifest with `sweep_id`, `sweeprun_id`, `bot_id`,
  `botrun_id`, `strategy_id`, `account_id`, and config hash.
- export Nautilus reports/cache rows into our row model after a backtest and
  periodically/durably during paper/live.

### 2. Can Entry/Exit Be Classified As A Set And PnL Calculated?

In `nuubot`: yes. A `PositionRow` is the lifecycle set. It owns orders and fills
and stores net PnL.

In Nautilus: yes if the bot/OMS shape creates the right position
boundaries. A Nautilus position has opening and closing order ids, realized PnL,
commissions, timestamps, and duration. Cache can return orders for a position.

Risk:

- `NETTING` can merge multiple cycles for the same instrument. That is bad for
  grid-level accounting.

Required rule:

- use `HEDGING` OMS or explicit position ids for grid levels and trade cycles.
- keep our own `round_trip_id`, `level_id`, and `component` fields for grid,
  hedge, DCA, and cascade analytics.

### 3. Is The Relationship 1 Bot -> Many Positions -> Many Orders -> Many Fills?

Target relationship: yes.

`nuubot` target:

```text
botrun 1 -> many positions
position 1 -> many orders
order 1 -> many fills
```

Nautilus can support the same shape when positions are not netted together.
The safe direction is:

- one `botrun` maps to one Nautilus strategy instance or one `strategy_id`.
- one grid level/cycle maps to one Nautilus position id.
- orders are submitted with enough local metadata to map back to botrun,
  component, level, and round trip.
- fills are read from Nautilus reports/cache and attached to our `order_id`.

### Order Placement And Ownership Rule

Use Nautilus `position_id` as the accounting/grouping key. Use
Hyperliquid/Nautilus `cloid` / `client_order_id` as the recovery and join key.
Store decoded metadata as DB columns instead of forcing charts and stats to
decode IDs.

Minimal target call shape:

```python
order = self.order_factory.limit(
    instrument_id=instrument_id,
    order_side=side,
    quantity=qty,
    price=price,
    reduce_only=reduce_only,
    client_order_id=client_order_id,
    tags=[
        f"botrun:{botrun_id}",
        f"component:{component}",
        f"level:{level_id}",
        f"role:{order_role}",
    ],
)

self.submit_order(order, position_id=position_id)
```

Nautilus order/fill evidence to rely on:

- order objects keep `client_order_id`, `position_id`, `tags`,
  `order_list_id`, `parent_order_id`, and linked order ids.
- fill events keep `client_order_id`, `venue_order_id`, `position_id`,
  `trade_id`, price, quantity, commission, and liquidity side.
- cache/report readers can join positions, orders, and fills.

Rules:

- `position_id` is the lifecycle/set id for grid level, hedge leg, DCA cycle, or
  cascade entry set.
- `client_order_id` is unique per order and should map to Hyperliquid `cloid`
  when the adapter supports it.
- Hyperliquid `cloid` is constrained to `0x` plus 32 hex characters, so compact
  encoding is required.
- `tags` are useful local/debug metadata, but not the only durable truth.
- do not make frontend/chart code decode `cloid`; export decoded columns.
- submit one order per grid level when each level should become its own
  position.
- use `submit_order_list` only for true linked order groups such as entry plus
  TP/SL, not for a whole grid.

### 4. How Does Nautilus Manage State And Persistence?

Nautilus manages runtime state through its cache, portfolio, execution engine,
and reports.

Backtest:

- backtest state can stay in memory for fast exploratory runs.
- after the run, orders, positions, fills, snapshots, account reports, and stats
  can be pulled from engine/cache/reports.

Live:

- live reconciliation aligns internal state with venue state.
- Nautilus docs recommend persisting execution events to the cache database for
  recovery and less dependence on venue history.

Project rule:

- fast sweeps may skip detailed persistence and save only summary/result rows.
- candidate sweepruns and all paper/live runs must persist our row model for
  charting and audit.
- do not rely only on Nautilus in-memory cache for anything we need after
  process exit.

### 5. What Stats Does Nautilus Calculate?

Nautilus provides:

- PnL stats.
- return stats.
- position-based stats.
- order-based stats.
- general stats such as profit factor and win rate.
- reports for orders, fills, positions, and accounts.
- Plotly tearsheets with equity curve, drawdown, monthly returns, stats table,
  and returns distribution.

Our own stats are still needed for:

- EV / EV%.
- grid-level metrics.
- hedge metrics.
- account-pair exposure.
- sweep distribution metrics.
- bot-specific diagnostics.
- backtest-vs-paper variance.

### 6. Can We Pull Records And Calculate Our Own Stats?

Yes.

Nautilus exposes orders, positions, fills, snapshots, account reports, and
result stats after backtests. Live reports can be generated periodically.

Required build:

- a small exporter that converts Nautilus reports/cache objects into our rows:
  `botrun`, `account`, `position`, `order`, `fill`, `event`, and result JSON.
- no custom stats engine first. Start with simple pandas/SQL calculations over
  exported rows.

## Main Differences

| Area | `nuubot` | Nautilus | Decision |
| --- | --- | --- | --- |
| Run identity | explicit `sweep_id`, `sweeprun_id`, `bot_id`, `botrun_id` columns | native `strategy_id`, `trader_id`, `account_id` | keep our manifest and export mapping |
| Position creation | can create position before submit as intent | position opens on first fill | keep local intent row if needed |
| Position grouping | product-defined lifecycle | OMS-defined lifecycle | use HEDGING/position ids for grid levels |
| Order metadata | explicit parent ids and raw exchange fields | `client_order_id`, `position_id`, `tags`, order lists, parent/linked ids | use `position_id` plus encoded `client_order_id`; persist decoded columns |
| Detail persistence | SQLite rows; can skip details for fast sweeps | cache in memory, optional cache DB, reports | export/persist our row model for evidence |
| Charting | ECharts reads persisted rows/result JSON | Plotly tearsheets and reports | use Nautilus reports as data, our ECharts as UI |
| Stats | custom sweep/result metrics | built-in PnL/return/general stats | use Nautilus base stats, compute project stats ourselves |

## Build List From This Mapping

- Run manifest: map `sweep_id`, `sweeprun_id`, `bot_id`, `botrun_id`,
  Nautilus `trader_id`, `strategy_id`, `account_id`, and config hash.
- Order helper: create `position_id`, encoded Hyperliquid-compatible
  `client_order_id` / `cloid`, and tags from one metadata object.
- Nautilus exporter: orders, fills, positions, account snapshots, events, and
  stats into our row/result shape.
- Position-id policy: prove HEDGING OMS or explicit `position_id` works for
  grid levels and does not collapse cycles.
- Persistence mode:
  - `summary`: fast exploratory sweeps.
  - `detail`: candidate backtests, paper, testnet, live.
- ECharts data API over our persisted rows.
- Backtest/live parity report using the same exported row shape.

## Sources

- `D:\rust\nuubot\wiki\design\sweeps.md`
- `D:\rust\nuubot\wiki\design\state.md`
- `D:\rust\nuubot\nuubot\datastore\schemas.py`
- `D:\rust\nuubot\nuubot\sweeps\sweeprun.py`
- `D:\rust\nuubot\nuubot\server\sweepmgr.py`
- `D:\rust\nuubot\nuubot\webgui\sweeps\list.py`
- `D:\rust\nautilus\research\2026-06-17-shared-position-implementation-for-nautilus-and-nuutrader6.md`
- https://nautilustrader.io/docs/latest/concepts/cache/
- https://nautilustrader.io/docs/latest/concepts/orders/
- https://nautilustrader.io/docs/latest/concepts/positions/
- https://nautilustrader.io/docs/latest/concepts/reports/
- https://nautilustrader.io/docs/latest/concepts/live/
- https://nautilustrader.io/docs/latest/concepts/portfolio/
