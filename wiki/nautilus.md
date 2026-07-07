# Nautilus

This page records `nuubot2` Nautilus behavior that has been directly checked.
Keep new engine idiosyncrasies here.

## Works

- `on_bar` receives completed bars for the backtest bar data we feed.
- `on_quote_tick` receives prepared `QuoteTick` data from
  `C:\workspace\data\nautilus\quotes\<SYMBOL>\<tf>\`.
- Market orders submitted from `on_quote_tick` fill on that same quote event:
  - BUY fills at `ask_price`.
  - SELL fills at `bid_price`.
- Bracket order lists work with quote ticks:
  - market entry BUY filled at quote ask.
  - take-profit SELL filled on a later quote at bid when bid crossed TP.
  - stop-loss SELL filled on a later quote at bid when bid crossed SL.
- Grid execution works through the real callback shape:
  - `on_bar` records a closed-bar signal as pending.
  - `on_quote_tick` may consume that signal only when
    `tick.ts_event > signal.ts_event`.
  - long grids enter with BUY orders and close/TP with SELL orders.
  - short grids enter with SELL orders and close/TP with BUY orders.
  - boundary exits cancel resting orders and market-close open grid positions.
  - final quote exits close any remaining active grid with `run_end` market
    orders.
- `ParquetDataCatalog.quote_ticks(start=<ns>, end=<ns>)` works with integer
  nanosecond bounds and should be used instead of loading a full catalog and
  filtering in Python.

## Bot Loop

Use `Bot` for nuubot2 domain language. `Strategy` is the Nautilus framework
base class/name only.

Use real Nautilus callbacks only:

```python
def on_bar(self, bar):
    # signal clock: calculate signal from closed signal bar

def on_quote_tick(self, tick):
    # execution clock: start/stop/update executor

def on_order_filled(self, event):
    # persist fill/order state

def on_position_closed(self, event):
    # persist closed bot result and PnL
```

Do not invent hooks like `on_signal_bar`. If helper methods are used, keep them
private and call them from real Nautilus hooks.

## Chart Overlays

Reports use generic chart overlay primitives:

- `overlays.boxes`: dashed rectangles built from chart `[x, y]` points.
- `overlays.lines`: dashed line segments built from chart `[x, y]` points.
- `chartSettings.overlays`: style map for `long`, `short`, `entry`, and
  `default`.

GridBot uses the same primitives for grid bounds and grid levels:

- long grid boxes/levels use the `long` style.
- short grid boxes/levels use the `short` style.

TradeBot uses the same primitives:

- TP/SL bounds are a dashed box.
- entry price is a separate dashed line using the `entry` style.

GridHedge should reuse these same overlay primitives instead of adding a
separate chart renderer.

Executor lifecycle is stored separately from orders and fills:

- `executor_start`: the executor instance starts from a signal.
- `executor_stop`: the executor stops on upper/lower boundary breach, run end,
  or another explicit stop reason.

GridBot dashed boxes are drawn from `executor_start` to `executor_stop`, not
from order timestamps. Once the tick breaches either bound, the executor cancels
resting orders, closes open positions, stores `executor_stop`, clears active
state, and waits for the next signal to start a new executor lifecycle.

## Timing

Candles keep separate timestamps:

```text
open_time_us  = candle identity / chart x-axis
close_time_us = candle close time
event_ts_us   = closed-candle delivery time to the bot
```

For backtests, `event_ts_us = close_time_us + 1`. `Bar.ts_event` uses
`event_ts_us` at the Nautilus adapter boundary.

When a 1h signal event and a quote/execution event share the same timestamp,
Nautilus delivered the quote first in local tests. Therefore the executor must
require:

```text
event.ts_event > signal.ts_event
```

This means a signal generated at `01:00:00` can first be acted on by:

| quotes | first possible action |
| --- | --- |
| 1s | `01:00:01` |
| 10s | `01:00:10` |
| 1m | `01:01:00` |

That timing difference is a real source of result drift between quote
granularities.

## Synthetic Quotes

Historical quote data is generated from Binance kline Parquet. This is the
standard backtest feed for now.

Do not use kline `high` and `low` as bid/ask. They are range extremes, not a
simultaneous spread.

Synthetic quote formula:

```text
mid = close
bid = mid * (1 - spread_bps / 20000)
ask = mid * (1 + spread_bps / 20000)
timestamp = close_time_us
```

Generated folders:

```text
C:\workspace\data\nautilus\quotes\BTCUSDT\1s\
C:\workspace\data\nautilus\quotes\BTCUSDT\10s\
C:\workspace\data\nautilus\quotes\BTCUSDT\1m\
```

## Performance

Nautilus-matched EMA/TradeBot benchmark, BTCUSDT Q1 2025:

| quotes | quote ticks | run seconds | bots | net pnl | diff vs 1s |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1s | 7,776,000 | 30.534548 | 47 | -8.59746771 | 0 |
| 10s | 777,600 | 3.133804 | 47 | -11.82701806 | -3.22955035 |
| 1m | 129,600 | 0.559100 | 46 | -8.57818431 | 0.01928340 |

Nautilus-matched EMA/TradeBot benchmark, BTCUSDT full year 2025:

| quotes | quote ticks | run seconds | bots | net pnl | diff vs 1s | speedup |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1s | 31,536,000 | 124.786973 | 192 | -23.17459956 | 0 | 1.00 |
| 10s | 3,153,600 | 12.750650 | 191 | -27.42636440 | -4.25176484 | 9.79 |
| 1m | 525,600 | 2.294653 | 191 | -33.07099814 | -9.89639858 | 54.38 |

For this benchmark, runtime scales roughly with quote count. `10s` is the
better speed/fidelity compromise than `1m`, but `1s` remains the baseline when
checking execution fidelity.

## Reliable

- Market order side pricing against quote ticks is reliable in local tests.
- Bracket market entry plus TP/SL child orders works in local quote-tick tests.
- A deterministic long+short grid scenario matched an independent manual
  verifier for fills, fees, position PnL, closed position count, and bot-level
  counting. The same verifier asserts stale pre-exit signals do not re-enter
  after a boundary exit, and checks order statuses/roles for filled and canceled
  grid orders. See `tests/test_grid_nautilus_manual_verifier.py`.
- Botmanager GridBot runs load the configured prepared quote catalog selected by
  `[general].quotes`.
- `1s`, `10s`, and `1m` catalogs can be generated once and reused.

## Not Reliable / Not Final

- 1s klines are not real quote ticks. They are used to generate synthetic
  quotes.
- Direct Python decision loops are not final backtest proof. Use them only as a
  fast verifier against Nautilus behavior.
- In the checked grid boundary scenario, Nautilus filled one eligible resting
  limit order from a quote tick before `on_quote_tick` boundary handling canceled
  the remaining resting grid orders. Do not assume every eligible grid limit
  order fills on the same quote tick before strategy code runs.
- Full Nautilus event processing is much slower than the direct verifier.
- Do not run multiple heavy full-year catalog comparisons in parallel. One
  earlier parallel run produced a transient Python object error; sequential
  runs succeeded.

## Commands

Generate BTCUSDT quote catalogs:

```powershell
python scripts\Generate-NautilusSyntheticQuotes.py --symbol BTCUSDT --months 2025-01 2025-02 2025-03 2025-04 2025-05 2025-06 2025-07 2025-08 2025-09 2025-10 2025-11 2025-12 --timeframes 1s 10s 1m --overwrite
```

Run Nautilus-matched comparison:

```powershell
python scripts\Compare-TradeBotNautilusQuoteFeeds.py --symbol BTCUSDT --start 2025-01-01 --end 2026-01-01 --quotes 1s 10s 1m
```

Run fast direct verifier:

```powershell
python scripts\Verifier.py --symbol BTCUSDT --start 2025-01-01 --end 2025-04-01 --quotes 1s 10s 1m
```

Run quote matching checks:

```powershell
python tests\test_nautilus_quote_order_matching.py
```

Run grid Nautilus/manual verifier:

```powershell
python tests\test_grid_nautilus_manual_verifier.py
```

