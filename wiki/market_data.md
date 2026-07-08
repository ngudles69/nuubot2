# Market Data

## Canonical Root

Use `C:\workspace\data`.

Do not use `D:\rust\nuubot\workspace\data` or `D:\workspace\data` for new data
work unless explicitly asked.

## Layout

Raw Binance archive:

```text
C:\workspace\data\binance\raw\spot\monthly\klines\<SYMBOL>\<tf>\*.zip
C:\workspace\data\binance\raw\spot\monthly\klines\<SYMBOL>\<tf>\*.zip.CHECKSUM
```

Queryable Parquet:

```text
C:\workspace\data\parquet\<SYMBOL>\<tf>\*.parquet
```

Signal candle data is loaded from the configured candle timeframe folder. For
example, a bot with `timeframe = "1h"` loads:

```text
C:\workspace\data\parquet\<SYMBOL>\1h\*.parquet
```

If a signaler also needs a higher timeframe such as `4h`, load that timeframe
from its own folder:

```text
C:\workspace\data\parquet\<SYMBOL>\4h\*.parquet
```

Do not use `1s` candle data as the signal candle source for a `1h` signaler.
`1s` data is the raw/source feed for preparing quote ticks and for generating
missing candle timeframes, not the runtime signal candle feed.

Prepared Nautilus data:

```text
C:\workspace\data\nautilus\quotes\<SYMBOL>\<tf>\...
```

Do not extract and keep CSVs. The ZIP is the raw source of truth. Parquet is
the working/query format.

## Candle Time Fields

Candle rows use UTC microsecond timestamps:

- `open_time_us`: candle identity, storage key, and chart x-axis bucket.
- `close_time_us`: candle's actual close timestamp.
- `event_ts_us`: adapter/runtime delivery timestamp for backtests, derived as
  `close_time_us + 1` when loading prepared candle data.

`event_ts_us` is not the candle identity. It is used to deliver a closed candle
to the bot. Signal markers are plotted by the signal event timestamp rounded
into the chart timeframe bucket. Transaction markers are plotted from their
actual quote/order fill timestamps.

## Kline Conversion

Use `scripts/kline2parquet.py` for native Binance kline ZIP-to-Parquet
conversion. It takes an input folder and an output folder, recursively finds
Binance kline ZIP files, and writes:

```text
<output>\<SYMBOL>\<timeframe>\<SYMBOL>-<timeframe>-<period>.parquet
```

Native Binance timeframes must come from matching Binance ZIPs: `1h` Parquet is
converted from `1h` ZIPs, `4h` Parquet is converted from `4h` ZIPs, and `1s`
Parquet is converted from `1s` ZIPs. Do not generate native Binance candle
timeframes from `1s` by default.

If the program needs a timeframe Binance does not provide, such as `10s`, create
that with a separate derivation utility from an appropriate source timeframe.
Runtime/backtest code must load prepared files from
`C:\workspace\data\parquet\<SYMBOL>\<timeframe>\` directly.

See [kline2parquet](kline2parquet.md) for options and examples.

This utility only creates kline Parquet. Use `scripts/kline2quotes.py` to create
prepared Nautilus quote catalogs under
`C:\workspace\data\nautilus\quotes\<SYMBOL>\<tf>\`.
See [kline2quotes](kline2quotes.md) for options and examples.

## Nautilus Quote Data

The live-shaped executor clock is `on_quote_tick`. Backtests should read
prepared Nautilus quote data instead of converting 1s klines on every run.

Until real historical bid/ask data is available, prepare synthetic quote ticks
once from kline Parquet:

- timestamp: `close_time_us`
- mid: `close`
- spread: configured `spread_bps`
- bid: `mid * (1 - spread_bps / 20000)`
- ask: `mid * (1 + spread_bps / 20000)`
- bid/ask size: derived from volume with a minimum size

Do not use kline `high` and `low` as bid/ask. They are range extremes, not a
simultaneous spread.

The prepared quote artifact should be produced as part of the monthly
download/convert process so repeated backtests reuse the same data.

Naming:

```text
C:\workspace\data\nautilus\quotes\BTCUSDT\1s\...
```

`C:\workspace\data\nautilus\quotes\BTCUSDT\1s\` is synthetic `QuoteTick` data
derived from BTCUSDT 1s klines.

Always prepare:

```text
C:\workspace\data\nautilus\quotes\BTCUSDT\1s\...
C:\workspace\data\nautilus\quotes\BTCUSDT\10s\...
C:\workspace\data\nautilus\quotes\BTCUSDT\1m\...
```

Native quote catalog timeframes should be produced from matching kline Parquet
when that native Binance timeframe exists. For example, `1m` quotes can be
prepared from `parquet\<SYMBOL>\1m\`.

`10s` and other non-native timeframes should be derived in a separate utility
from an explicitly chosen source timeframe.

Future prepared quote folders may use coarser derived source bars, for example:

```text
C:\workspace\data\nautilus\quotes\BTCUSDT\15s\...
C:\workspace\data\nautilus\quotes\BTCUSDT\5m\...
```

The `<tf>` folder names the source kline timeframe used to prepare the synthetic
quotes, not a claim that Binance supplied real quote ticks at that interval.

Binance spot kline intervals currently include native `1s`, then minute
intervals such as `1m`, `3m`, `5m`, `15m`, and `30m`. It does not provide native
`10s` or `15s` klines; those folders are derived from 1s data when prepared.

Bot configs select this prepared quote dataset with:

```toml
[general]
symbol = "BTCUSDT"
timeframe = "1h"
quotes = "1s"
```

Here `timeframe` is the signal bar timeframe and `quotes` is the prepared
Nautilus quote source folder.

## Scripts

Download historical Binance spot `1s` kline ZIPs:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\Download-Binance1sKlines.ps1
```

Convert raw ZIPs directly to Parquet:

```bash
uv run python scripts/kline2parquet.py --input-folder /home/pc/workspace/data/binance/raw/spot --output-folder /home/pc/workspace/data/parquet
```

Force rewrite Parquet after converter changes:

```bash
uv run python scripts/kline2parquet.py --input-folder /home/pc/workspace/data/binance/raw/spot --output-folder /home/pc/workspace/data/parquet --force
```

Planned generated-data step:

```bash
uv run python scripts/kline2quotes.py --input-folder /home/pc/workspace/data/parquet/BTCUSDT/1m --output-folder /home/pc/workspace/data/nautilus/quotes --symbol BTCUSDT --timeframe 1m --month 2025-01
```

Default converter inputs/outputs:

```text
source: C:\workspace\data\parquet\<SYMBOL>\<tf>\
output: C:\workspace\data\nautilus\quotes\<SYMBOL>\<tf>\
```

Parameters:

```text
--symbol BTCUSDT
--month 2025-01
--timeframe 1m
--spread-bps 1.0
--min-size 0.000001
--force
```

The kline converter reads CSVs from inside ZIPs and writes ZSTD Parquet. It
normalizes mixed Binance timestamp units to:

- `open_time_us`
- `close_time_us`

## Current 1s Inventory

Verified on `2026-07-06`.

Symbols:

```text
BTCUSDT
ETHUSDT
BNBUSDT
DOGEUSDT
LINKUSDT
SOLUSDT
PAXGUSDT
TRUMPUSDT
HYPERUSDT
```

Raw ZIPs:

```text
658 files
32,490,797,751 bytes
30.259 GiB
```

Parquet:

```text
658 files
35,824,138,843 bytes
33.364 GiB
```

Observed Parquet/ZIP ratio: `1.102x`.

## Completion Proof

- Binance `.zip.CHECKSUM` files present: `658`.
- Hash failures: `0`.
- Missing checksums: `0`.
- Conversion failures: `0`.
- Leftover `.download` files: `0`.
- CSVs were not extracted to disk.

## Nautilus Quote Proof

BTCUSDT January 2025 was prepared and read back through Nautilus
`ParquetDataCatalog`:

```powershell
python scripts\Generate-NautilusSyntheticQuotes.py --symbol BTCUSDT --months 2025-01 --timeframes 1m --overwrite
python scripts\Generate-NautilusSyntheticQuotes.py --symbol BTCUSDT --months 2025-01 --timeframes 10s --overwrite
python scripts\Generate-NautilusSyntheticQuotes.py --symbol BTCUSDT --months 2025-01 --timeframes 1s --overwrite
```

Read-back counts:

| quotes | ticks |
| --- | ---: |
| 1s | 2,678,400 |
| 10s | 267,840 |
| 1m | 44,640 |

BTCUSDT January-March 2025 generated quote data:

| quotes | ticks |
| --- | ---: |
| 1s | 7,776,000 |
| 10s | 777,600 |
| 1m | 129,600 |

Minimal Nautilus quote-feed backtest timing for January-March 2025, using the
same 1h signal bars and no trading logic:

| quotes | load seconds | run seconds | quote callbacks | bar callbacks |
| --- | ---: | ---: | ---: | ---: |
| 1m | 0.148 | 0.519 | 129,600 | 2,160 |
| 1s | 1.473 | 28.968 | 7,776,000 | 2,160 |

This benchmark measures event-feed overhead only. Full bot timing must be
checked again after TradeBot consumes `on_quote_tick`.

Quote-driven EMA/TradeBot decision benchmark for January-March 2025:

```powershell
python scripts\Verifier.py --symbol BTCUSDT --start 2025-01-01 --end 2025-04-01 --quotes 1s 10s 1m
```

This uses the prepared quote catalogs and the `TradeExecutor` math directly.
It is a performance/fidelity benchmark, not final Nautilus order/fill
accounting.

| quotes | run seconds | bots | wins | losses | win rate | net pnl | diff vs 1s | speedup vs 1s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1s | 1.227936 | 47 | 11 | 36 | 23.40425532 | -8.59928044 | 0 | 1.00 |
| 10s | 0.120224 | 47 | 10 | 37 | 21.27659574 | -11.82740198 | -3.22812154 | 10.21 |
| 1m | 0.020542 | 46 | 11 | 35 | 23.91304348 | -8.57621294 | 0.02306750 | 59.78 |

For this window, `1m` was much faster and net PnL was nearly identical to `1s`,
but it completed one fewer bot in the narrow decision benchmark. Keep comparing
against `1s` until the full Nautilus TradeBot path is wired.

Full-year 2025 quote generation:

| quotes | ticks |
| --- | ---: |
| 1s | 31,536,000 |
| 10s | 3,153,600 |
| 1m | 525,600 |

Quote-driven EMA/TradeBot performance/fidelity benchmark by quarter and full
year, using `1s` as the fidelity baseline:

| window | quotes | run seconds | bots | wins | losses | net pnl | avg abs pnl | net diff vs 1s | avg abs diff | speedup |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Q1 | 1s | 1.232660 | 47 | 11 | 36 | -8.59928044 | 1.43776814 | 0 | 0 | 1.00 |
| Q1 | 10s | 0.130399 | 47 | 10 | 37 | -11.82740198 | 1.44004087 | -3.22812154 | 0.00227273 | 9.45 |
| Q1 | 1m | 0.020836 | 46 | 11 | 35 | -8.57621294 | 1.52555424 | 0.02306750 | 0.08778610 | 59.16 |
| Q2 | 1s | 1.246640 | 51 | 11 | 40 | -10.48808035 | 1.08715730 | 0 | 0 | 1.00 |
| Q2 | 10s | 0.128225 | 52 | 11 | 41 | -12.16343416 | 1.10196118 | -1.67535381 | 0.01480388 | 9.72 |
| Q2 | 1m | 0.021620 | 51 | 10 | 41 | -17.25550331 | 1.14283205 | -6.76742296 | 0.05567475 | 57.66 |
| Q3 | 1s | 1.269800 | 48 | 10 | 38 | -3.57933129 | 0.82392231 | 0 | 0 | 1.00 |
| Q3 | 10s | 0.133626 | 48 | 11 | 37 | -0.03304581 | 0.88157605 | 3.54628548 | 0.05765374 | 9.50 |
| Q3 | 1m | 0.021421 | 48 | 11 | 37 | -2.28880335 | 0.87825172 | 1.29052794 | 0.05432941 | 59.28 |
| Q4 | 1s | 1.259090 | 45 | 10 | 35 | -5.76295220 | 1.26785599 | 0 | 0 | 1.00 |
| Q4 | 10s | 0.130384 | 45 | 9 | 36 | -8.83072850 | 1.25599102 | -3.06777630 | -0.01186497 | 9.66 |
| Q4 | 1m | 0.023216 | 45 | 9 | 36 | -10.79384338 | 1.31938128 | -5.03089118 | 0.05152529 | 54.23 |
| 2025 | 1s | 4.726227 | 192 | 44 | 148 | -23.17665150 | 1.15530445 | 0 | 0 | 1.00 |
| 2025 | 10s | 0.461646 | 191 | 42 | 149 | -27.42881559 | 1.17238686 | -4.25216409 | 0.01708241 | 10.24 |
| 2025 | 1m | 0.081747 | 191 | 43 | 148 | -33.06779612 | 1.21428579 | -9.89114462 | 0.05898134 | 57.82 |

For this direct decision benchmark, `10s` is a better fidelity/speed compromise
than `1m`: roughly 10x faster than `1s`, one fewer full-year bot, and smaller
full-year net/average-absolute-PnL drift than `1m`. `1m` is much faster but
shows larger quarterly and full-year result drift.

## Nautilus Matching Check

`scripts\Verifier.py` is a fast direct-loop verifier. It does
not use Nautilus order matching.

`scripts\Compare-TradeBotNautilusQuoteFeeds.py` runs the same quote feeds
through Nautilus callbacks and market order fills.

Deterministic fill check:

- market BUY on a quote filled at the quote `ask_price` on the same quote
  timestamp.
- market SELL on a quote filled at the quote `bid_price` on the same quote
  timestamp.

So the observed 1s/10s/1m differences are not from Nautilus delaying market
fills to a later quote. They come from quote-feed sampling:

- `1s` can first act about 1 second after the closed signal bar.
- `10s` can first act about 10 seconds after the closed signal bar.
- `1m` can first act about 60 seconds after the closed signal bar.

Coarser quote feeds also sample fewer exit opportunities, so TP/SL can happen
later and sometimes flip outcome.

Q1 2025 Nautilus-matched TradeBot result:

| quotes | run seconds | bots | wins | losses | net pnl | avg abs pnl | net diff vs 1s | speedup |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1s | 30.689026 | 47 | 11 | 36 | -8.59746771 | 1.43772400 | 0 | 1.00 |
| 10s | 3.122907 | 47 | 10 | 37 | -11.82701806 | 1.44011107 | -3.22955035 | 9.83 |
| 1m | 0.557644 | 46 | 11 | 35 | -8.57818431 | 1.52555470 | 0.01928340 | 55.03 |

The Q1 Nautilus-matched result closely matches the direct verifier, but full
Nautilus event processing is much slower.

## DuckDB Query Example

```sql
SELECT *
FROM read_parquet('C:/workspace/data/parquet/BTCUSDT/1s/*.parquet')
WHERE open_time_us BETWEEN 1502942428000000 AND 1504223999000000;
```
