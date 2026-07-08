# kline2parquet

`scripts/kline2parquet.py` converts Binance spot kline ZIP files into
normalized Parquet files.

Use this utility after downloading new Binance kline archives for a symbol or
timeframe. It recursively scans an input folder for ZIP filenames that look like
Binance klines, such as:

```text
BTCUSDT-1m-2025-01.zip
BTCUSDT-1h-2025-01.zip
BTCUSDT-4h-2026-06-30.zip
```

It reads the CSV from inside each ZIP and writes:

```text
<output-folder>/<SYMBOL>/<timeframe>/<original-zip-stem>.parquet
```

The utility preserves the native Binance interval. A `1h` ZIP creates `1h`
Parquet, a `4h` ZIP creates `4h` Parquet, and a `1s` ZIP creates `1s` Parquet.
It does not create `1h` or `4h` data from `1s`. If a missing non-native
timeframe such as `10s` is needed, create it with a separate derivation utility
from a suitable source timeframe.

This utility only creates normalized kline Parquet. It does not create Nautilus
`QuoteTick` catalogs under `nautilus/quotes`.

## Output Columns

Each Parquet file contains:

```text
symbol
tf
source_period
source_zip
open_time_us
open
high
low
close
volume
close_time_us
quote_volume
trade_count
taker_buy_base_volume
taker_buy_quote_volume
```

`open_time_us` and `close_time_us` are normalized to UTC microseconds. The
converter handles Binance files that contain either millisecond or microsecond
timestamps.

## Options

```text
-i, --input-folder
```

Required. Folder to scan recursively for Binance kline ZIP files.

```text
-o, --output-folder
```

Required. Output root. The converter creates `<output>/<SYMBOL>/<timeframe>/`
as needed.

```text
--symbol, --symbols
```

Optional symbol filter. Accepts one or more symbols, or comma-separated symbols.
Symbols are matched case-insensitively after uppercasing the filter.

```text
--timeframe, --timeframes
```

Optional Binance interval filter. Accepts one or more intervals, or
comma-separated intervals, such as `1s`, `1m`, `1h`, or `4h`.

```text
--period, --periods
```

Optional source-period filter. Use `monthly` or `daily`. The converter detects
this from the path when the path contains `monthly` or `daily`, otherwise from
the filename date shape.

```text
--force, --overwrite
```

Rebuild output files even when the matching Parquet file already exists.
Without this flag, existing outputs are skipped.

## Common Commands

Convert all Binance raw kline ZIPs under the local Linux data root:

```bash
uv run python scripts/kline2parquet.py \
  --input-folder /home/pc/workspace/data/binance/raw/spot \
  --output-folder /home/pc/workspace/data/parquet
```

Convert only BTCUSDT monthly `1m`, `1h`, and `4h` files:

```bash
uv run python scripts/kline2parquet.py \
  --input-folder /home/pc/workspace/data/binance/raw/spot/monthly/klines/BTCUSDT \
  --output-folder /home/pc/workspace/data/parquet \
  --symbol BTCUSDT \
  --timeframe 1m 1h 4h \
  --period monthly
```

Convert the native BTCUSDT timeframes used by the sweep configs:

```bash
uv run python scripts/kline2parquet.py \
  --input-folder /home/pc/workspace/data/binance/raw/spot/monthly/klines/BTCUSDT \
  --output-folder /home/pc/workspace/data/parquet \
  --symbol BTCUSDT \
  --timeframe 1m 1h 4h
```

Force rebuild an existing symbol/timeframe:

```bash
uv run python scripts/kline2parquet.py \
  --input-folder /home/pc/workspace/data/binance/raw/spot/monthly/klines/BTCUSDT/1h \
  --output-folder /home/pc/workspace/data/parquet \
  --symbol BTCUSDT \
  --timeframe 1h \
  --force
```

Convert one folder of daily ZIPs:

```bash
uv run python scripts/kline2parquet.py \
  --input-folder /home/pc/workspace/data/binance/raw/spot/daily/klines/BTCUSDT/1m \
  --output-folder /home/pc/workspace/data/parquet \
  --period daily
```
