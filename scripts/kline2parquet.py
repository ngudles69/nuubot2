from __future__ import annotations

import argparse
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import polars as pl


KLINE_ZIP_RE = re.compile(
    r"^(?P<symbol>[A-Z0-9]+)-(?P<timeframe>(?:\d+mo|\d+[smhdw]))-(?P<period>\d{4}-\d{2}(?:-\d{2})?)\.zip$"
)

KLINE_COLUMNS = [
    "open_time",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "close_time",
    "quote_volume",
    "trade_count",
    "taker_buy_base_volume",
    "taker_buy_quote_volume",
    "unused",
]

CSV_SCHEMA = {
    "open_time": pl.Int64,
    "open": pl.Float64,
    "high": pl.Float64,
    "low": pl.Float64,
    "close": pl.Float64,
    "volume": pl.Float64,
    "close_time": pl.Int64,
    "quote_volume": pl.Float64,
    "trade_count": pl.Int64,
    "taker_buy_base_volume": pl.Float64,
    "taker_buy_quote_volume": pl.Float64,
    "unused": pl.Utf8,
}

TS_MS_CUTOFF = 100_000_000_000_000


@dataclass(frozen=True, slots=True)
class KlineZip:
    path: Path
    symbol: str
    timeframe: str
    period_id: str
    source_period: str


def main() -> None:
    args = parse_args()
    input_folder = args.input_folder.resolve()
    output_folder = args.output_folder.resolve()

    if not input_folder.exists():
        raise SystemExit(f"input folder not found: {input_folder}")
    if not input_folder.is_dir():
        raise SystemExit(f"input path is not a folder: {input_folder}")

    symbols = normalize_filter(args.symbols, upper=True)
    timeframes = normalize_filter(args.timeframes)
    source_periods = normalize_filter(args.periods)

    converted = skipped = ignored = failed = 0
    failures: list[tuple[Path, str]] = []

    for zip_info in scan_kline_zips(input_folder, symbols, timeframes, source_periods):
        out_dir = output_folder / zip_info.symbol / zip_info.timeframe
        out_path = out_dir / f"{zip_info.path.stem}.parquet"
        if out_path.exists() and not args.force:
            skipped += 1
            print(f"SKIP {zip_info.symbol} {zip_info.timeframe} {zip_info.path.name}")
            continue

        try:
            rows, first_ts, last_ts = convert_zip(zip_info, out_path, args.force)
            converted += 1
            print(
                f"OK   {zip_info.symbol} {zip_info.timeframe} {zip_info.path.name} "
                f"rows={rows} first={first_ts} last={last_ts}"
            )
        except Exception as exc:
            failed += 1
            failures.append((zip_info.path, str(exc)))
            print(f"FAIL {zip_info.path} {exc}")

    for path in input_folder.rglob("*.zip"):
        if KLINE_ZIP_RE.match(path.name):
            continue
        ignored += 1

    print()
    print(f"SUMMARY converted={converted} skipped={skipped} ignored={ignored} failed={failed}")

    if failures:
        print()
        print("FAILURES")
        for path, error in failures:
            print(f"zip={path} error={error}")
        raise SystemExit(1)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Convert Binance kline ZIP files to normalized Parquet without deriving new intervals."
    )
    parser.add_argument("-i", "--input-folder", type=Path, required=True, help="Folder to scan recursively for Binance kline ZIP files.")
    parser.add_argument("-o", "--output-folder", type=Path, required=True, help="Output root. Files are written under <output>/<symbol>/<timeframe>/.")
    parser.add_argument("--symbol", "--symbols", dest="symbols", nargs="+", help="Optional symbol filter, e.g. BTCUSDT or BTCUSDT ETHUSDT.")
    parser.add_argument("--timeframe", "--timeframes", dest="timeframes", nargs="+", help="Optional interval filter, e.g. 1m 1h 4h.")
    parser.add_argument("--period", "--periods", dest="periods", nargs="+", help="Optional source period filter, e.g. monthly or daily.")
    parser.add_argument("--force", "--overwrite", dest="force", action="store_true", help="Rebuild Parquet files even when the output already exists.")
    return parser.parse_args()


def normalize_filter(values: list[str] | None, *, upper: bool = False) -> set[str]:
    if not values:
        return set()
    tokens: set[str] = set()
    for value in values:
        for token in value.split(","):
            token = token.strip()
            if token:
                tokens.add(token.upper() if upper else token)
    return tokens


def scan_kline_zips(
    input_folder: Path,
    symbols: set[str],
    timeframes: set[str],
    source_periods: set[str],
) -> Iterable[KlineZip]:
    for zip_path in sorted(input_folder.rglob("*.zip")):
        match = KLINE_ZIP_RE.match(zip_path.name)
        if not match:
            continue
        symbol = match.group("symbol")
        timeframe = match.group("timeframe")
        period_id = match.group("period")
        source_period = detect_source_period(zip_path, period_id)
        if symbols and symbol not in symbols:
            continue
        if timeframes and timeframe not in timeframes:
            continue
        if source_periods and source_period not in source_periods:
            continue
        yield KlineZip(zip_path, symbol, timeframe, period_id, source_period)


def detect_source_period(zip_path: Path, period_id: str) -> str:
    parts = {part.lower() for part in zip_path.parts}
    if "monthly" in parts:
        return "monthly"
    if "daily" in parts:
        return "daily"
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", period_id):
        return "daily"
    if re.fullmatch(r"\d{4}-\d{2}", period_id):
        return "monthly"
    return "unknown"


def convert_zip(zip_info: KlineZip, out_path: Path, force: bool) -> tuple[int, int | None, int | None]:
    csv_name = single_csv_name(zip_info.path)
    skip_rows = 1 if zip_has_header(zip_info.path, csv_name) else 0
    with zipfile.ZipFile(zip_info.path) as zf:
        with zf.open(csv_name) as csv_file:
            frame = pl.read_csv(
                csv_file,
                has_header=False,
                skip_rows=skip_rows,
                new_columns=KLINE_COLUMNS,
                schema_overrides=CSV_SCHEMA,
            )

    normalized = normalize_frame(frame, zip_info)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.with_name(f".{out_path.name}.tmp")
    if tmp_path.exists():
        tmp_path.unlink()
    if out_path.exists() and force:
        out_path.unlink()
    normalized.write_parquet(tmp_path, compression="zstd")
    tmp_path.replace(out_path)

    summary = normalized.select(
        pl.len().alias("rows"),
        pl.min("open_time_us").alias("first_ts"),
        pl.max("open_time_us").alias("last_ts"),
    ).row(0, named=True)
    return int(summary["rows"]), summary["first_ts"], summary["last_ts"]


def single_csv_name(zip_path: Path) -> str:
    with zipfile.ZipFile(zip_path) as zf:
        csv_names = [
            name
            for name in zf.namelist()
            if name.lower().endswith(".csv") and not Path(name).name.startswith(".") and "__macosx" not in name.lower()
        ]
    if len(csv_names) != 1:
        raise RuntimeError(f"expected one CSV inside ZIP, found {len(csv_names)}")
    return csv_names[0]


def zip_has_header(zip_path: Path, csv_name: str) -> bool:
    with zipfile.ZipFile(zip_path) as zf:
        with zf.open(csv_name) as csv_file:
            first_line = csv_file.readline().decode("utf-8-sig", errors="replace").strip()
    first_cell = first_line.split(",", 1)[0].strip()
    return not first_cell.isdigit()


def normalize_frame(frame: pl.DataFrame, zip_info: KlineZip) -> pl.DataFrame:
    return frame.select(
        pl.lit(zip_info.symbol).alias("symbol"),
        pl.lit(zip_info.timeframe).alias("tf"),
        pl.lit(zip_info.source_period).alias("source_period"),
        pl.lit(zip_info.path.name).alias("source_zip"),
        normalize_ts("open_time").alias("open_time_us"),
        pl.col("open"),
        pl.col("high"),
        pl.col("low"),
        pl.col("close"),
        pl.col("volume"),
        normalize_ts("close_time").alias("close_time_us"),
        pl.col("quote_volume"),
        pl.col("trade_count"),
        pl.col("taker_buy_base_volume"),
        pl.col("taker_buy_quote_volume"),
    )


def normalize_ts(column: str) -> pl.Expr:
    return (
        pl.when(pl.col(column) < TS_MS_CUTOFF)
        .then(pl.col(column) * 1000)
        .otherwise(pl.col(column))
        .cast(pl.Int64)
    )


if __name__ == "__main__":
    main()
