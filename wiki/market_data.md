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

Do not extract and keep CSVs. The ZIP is the raw source of truth. Parquet is
the working/query format.

## Scripts

Download historical Binance spot `1s` kline ZIPs:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\Download-Binance1sKlines.ps1
```

Convert raw ZIPs directly to Parquet:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\Convert-BinanceKlinesToParquet.ps1 -Root C:\workspace\data
```

Force rewrite Parquet after converter changes:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\Convert-BinanceKlinesToParquet.ps1 -Root C:\workspace\data -Overwrite
```

The converter uses DuckDB through `uv`, loads `zipfs`, reads CSVs from inside
ZIPs, and writes ZSTD Parquet. It normalizes mixed Binance timestamp units to:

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

## DuckDB Query Example

```sql
SELECT *
FROM read_parquet('C:/workspace/data/parquet/BTCUSDT/1s/*.parquet')
WHERE open_time_us BETWEEN 1502942428000000 AND 1504223999000000;
```
