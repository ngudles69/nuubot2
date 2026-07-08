param(
    [string]$Root = "C:\workspace\data",
    [string[]]$Periods = @("monthly"),
    [string[]]$Symbols,
    [string[]]$Timeframes,
    [switch]$Overwrite
)

$ErrorActionPreference = "Stop"

$argsList = @("--root", $Root)
if ($Periods -and $Periods.Count -gt 0) {
    $argsList += "--periods"
    $argsList += $Periods
}
if ($Symbols -and $Symbols.Count -gt 0) {
    $argsList += "--symbols"
    $argsList += $Symbols
}
if ($Timeframes -and $Timeframes.Count -gt 0) {
    $argsList += "--timeframes"
    $argsList += $Timeframes
}
if ($Overwrite) {
    $argsList += "--overwrite"
}

@'
import argparse
import os
import zipfile
from pathlib import Path

import duckdb


def sql_string(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


parser = argparse.ArgumentParser()
parser.add_argument("--root", default=r"C:\workspace\data")
parser.add_argument("--periods", nargs="*", default=["monthly"])
parser.add_argument("--symbols", nargs="*")
parser.add_argument("--timeframes", nargs="*")
parser.add_argument("--overwrite", action="store_true")
args = parser.parse_args()
periods = set(args.periods or [])
symbols = set(args.symbols or [])
timeframes = set(args.timeframes or [])

root = Path(args.root)
raw = root / "binance" / "raw" / "spot"
out_root = root / "parquet"

if not raw.exists():
    raise SystemExit(f"Raw Binance root not found: {raw}")

con = duckdb.connect(":memory:")
con.execute("INSTALL zipfs FROM community")
con.execute("LOAD zipfs")

converted = skipped = failed = 0
failures = []

for zip_path in sorted(raw.glob("*/klines/*/*/*.zip")):
    rel = zip_path.relative_to(raw)
    period, kind, symbol, tf, filename = rel.parts
    if kind != "klines":
        continue
    if periods and period not in periods:
        continue
    if symbols and symbol not in symbols:
        continue
    if timeframes and tf not in timeframes:
        continue

    out_dir = out_root / symbol / tf
    out_path = out_dir / (zip_path.stem + ".parquet")
    if out_path.exists() and not args.overwrite:
        skipped += 1
        print(f"SKIP {symbol} {tf} {zip_path.stem}")
        continue

    try:
        with zipfile.ZipFile(zip_path) as zf:
            csv_names = [name for name in zf.namelist() if name.lower().endswith(".csv")]
        if len(csv_names) != 1:
            raise RuntimeError(f"expected one CSV inside ZIP, found {len(csv_names)}")

        out_dir.mkdir(parents=True, exist_ok=True)
        zip_uri = zip_path.as_posix()
        src = f"zip://{zip_uri}/{csv_names[0]}"
        dst = out_path.as_posix()

        con.execute(f"""
            COPY (
              SELECT
                {sql_string(symbol)} AS symbol,
                {sql_string(tf)} AS tf,
                {sql_string(period)} AS source_period,
                {sql_string(zip_path.name)} AS source_zip,
                CASE
                  WHEN column00::BIGINT < 100000000000000 THEN column00::BIGINT * 1000
                  ELSE column00::BIGINT
                END AS open_time_us,
                column01::DOUBLE AS open,
                column02::DOUBLE AS high,
                column03::DOUBLE AS low,
                column04::DOUBLE AS close,
                column05::DOUBLE AS volume,
                CASE
                  WHEN column06::BIGINT < 100000000000000 THEN column06::BIGINT * 1000
                  ELSE column06::BIGINT
                END AS close_time_us,
                column07::DOUBLE AS quote_volume,
                column08::BIGINT AS trade_count,
                column09::DOUBLE AS taker_buy_base_volume,
                column10::DOUBLE AS taker_buy_quote_volume
              FROM read_csv({sql_string(src)}, header=false, sample_size=1000)
            ) TO {sql_string(dst)}
            (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 100000)
        """)

        rows, first_ts, last_ts = con.execute(
            f"SELECT count(*), min(open_time_us), max(open_time_us) FROM read_parquet({sql_string(dst)})"
        ).fetchone()
        converted += 1
        print(f"OK   {symbol} {tf} {zip_path.stem} rows={rows} first={first_ts} last={last_ts}")
    except Exception as exc:
        failed += 1
        failures.append((str(zip_path), str(out_path), str(exc)))
        print(f"FAIL {symbol} {tf} {zip_path.stem} {exc}")

print()
print(f"SUMMARY converted={converted} skipped={skipped} failed={failed}")

if failures:
    print()
    print("FAILURES")
    for zip_file, parquet_file, error in failures:
        print(f"zip={zip_file} parquet={parquet_file} error={error}")
    raise SystemExit(1)
'@ | uv run --with duckdb py - @argsList
