# kline2quotes

`scripts/kline2quotes.py` creates Nautilus synthetic `QuoteTick` catalogs from
normalized kline Parquet.

Use this utility after `scripts/kline2parquet.py` has created kline Parquet
under folders such as:

```text
<data-root>/parquet/BTCUSDT/1m/BTCUSDT-1m-2025-01.parquet
```

It writes Nautilus catalog data under:

```text
<output-folder>/<SYMBOL>/<timeframe>/data/quote_tick/<SYMBOL>.BINANCE/*.parquet
```

The utility preserves the source timeframe. A `BTCUSDT/1m` kline source creates
a `BTCUSDT/1m` quote catalog. It does not derive `10s` from `1s`, and it does
not derive native timeframes from other timeframes.

## Quote Model

Until real historical bid/ask data is available, each synthetic quote uses:

```text
timestamp = close_time_us
mid = close
bid = mid * (1 - spread_bps / 20000)
ask = mid * (1 + spread_bps / 20000)
bid_size = max(volume / 2, min_size)
ask_size = max(volume / 2, min_size)
```

Do not use kline high/low values as bid/ask prices. They are range extremes, not
a simultaneous market spread.

The converter sorts each source kline file by `close_time_us` before writing
Nautilus quote ticks. Some older Binance monthly parquet files may not be
stored in timestamp order, and Nautilus requires monotonic quote timestamps.

## Instrument Metadata

The utility only converts symbols with explicit Nautilus instrument metadata in
the script. Unsupported symbols fail fast with a clear error. Do not add a
guessing fallback for new symbols; add confirmed instrument metadata first.

Current supported symbols:

```text
ADAUSDT
BTCUSDT
ETHUSDT
```

## Options

```text
-i, --input-folder
```

Required. Folder to scan recursively for normalized kline Parquet files.

```text
-o, --output-folder
```

Required. Output root. The converter creates
`<output>/<SYMBOL>/<timeframe>/` as needed.

```text
--symbol, --symbols
```

Optional symbol filter. Accepts one or more symbols, or comma-separated symbols.

```text
--timeframe, --timeframes
```

Optional source timeframe filter. Accepts one or more timeframes, or
comma-separated timeframes.

```text
--month, --months
```

Optional month filter like `2025-01`. It matches filename period prefixes, so
it can select monthly files and daily files within that month.

```text
--spread-bps
```

Synthetic bid/ask spread in basis points. Default: `1.0`.

```text
--min-size
```

Minimum bid and ask size. Default: `0.000001`.

```text
--chunk-rows
```

Maximum kline rows processed per Nautilus write chunk. Default: `250000`.

```text
--force, --overwrite
```

Delete and rebuild an existing quote catalog. Without this flag, an existing
catalog is skipped.

## Common Commands

Create the BTCUSDT `1m` quote catalog needed by the current sweep:

```bash
uv run python scripts/kline2quotes.py \
  --input-folder /home/pc/workspace/data/parquet/BTCUSDT/1m \
  --output-folder /home/pc/workspace/data/nautilus/quotes \
  --symbol BTCUSDT \
  --timeframe 1m \
  --month 2025-01 2025-02 2025-03 2025-04 2025-05 2025-06
```

Force rebuild the same catalog:

```bash
uv run python scripts/kline2quotes.py \
  --input-folder /home/pc/workspace/data/parquet/BTCUSDT/1m \
  --output-folder /home/pc/workspace/data/nautilus/quotes \
  --symbol BTCUSDT \
  --timeframe 1m \
  --month 2025-01 2025-02 2025-03 2025-04 2025-05 2025-06 \
  --force
```

Create all available BTCUSDT `1m` quotes:

```bash
uv run python scripts/kline2quotes.py \
  --input-folder /home/pc/workspace/data/parquet/BTCUSDT/1m \
  --output-folder /home/pc/workspace/data/nautilus/quotes \
  --symbol BTCUSDT \
  --timeframe 1m
```

Scan the full Parquet root but only convert BTCUSDT `1m`:

```bash
uv run python scripts/kline2quotes.py \
  --input-folder /home/pc/workspace/data/parquet \
  --output-folder /home/pc/workspace/data/nautilus/quotes \
  --symbol BTCUSDT \
  --timeframe 1m
```
