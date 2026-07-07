from __future__ import annotations

import argparse
import shutil
from pathlib import Path

import polars as pl


TF_US = {
    "1h": 3_600_000_000,
    "4h": 14_400_000_000,
}


def main() -> None:
    args = parse_args()
    source_dir = args.root / "parquet" / args.symbol / "1s"
    if not source_dir.exists():
        raise SystemExit(f"missing source directory: {source_dir}")
    for timeframe in args.timeframes:
        if timeframe not in TF_US:
            raise SystemExit(f"unsupported timeframe: {timeframe}")
        out_dir = args.root / "parquet" / args.symbol / timeframe
        prepare_out_dir(out_dir, args.root / "parquet", args.overwrite)
        for path in source_files(source_dir, args.months):
            out_path = out_dir / path.name.replace("-1s-", f"-{timeframe}-")
            if out_path.exists() and not args.overwrite:
                print(f"SKIP {args.symbol} {timeframe} {out_path.name}")
                continue
            frame = aggregate_file(path, timeframe)
            frame.write_parquet(out_path, compression="zstd")
            print(f"OK   {args.symbol} {timeframe} {out_path.name} rows={frame.height}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate missing candle Parquet from canonical 1s candle Parquet.")
    parser.add_argument("--root", type=Path, default=Path(r"C:\workspace\data"))
    parser.add_argument("--symbol", default="BTCUSDT")
    parser.add_argument("--timeframes", nargs="+", default=["1h", "4h"])
    parser.add_argument("--months", nargs="*", help="Month filters like 2025-01. Omit to convert all source files.")
    parser.add_argument("--overwrite", action="store_true")
    return parser.parse_args()


def source_files(source_dir: Path, months: list[str] | None) -> list[Path]:
    files = sorted(source_dir.glob("*.parquet"))
    if months:
        files = [path for path in files if any(month in path.stem for month in months)]
    if not files:
        raise SystemExit(f"no source parquet files matched in {source_dir}")
    return files


def prepare_out_dir(out_dir: Path, parquet_root: Path, overwrite: bool) -> None:
    out_dir = out_dir.resolve()
    parquet_root = parquet_root.resolve()
    if overwrite and out_dir.exists():
        if parquet_root not in out_dir.parents:
            raise SystemExit(f"refusing to delete outside parquet root: {out_dir}")
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)


def aggregate_file(path: Path, timeframe: str) -> pl.DataFrame:
    interval_us = TF_US[timeframe]
    return (
        pl.scan_parquet(str(path))
        .with_columns(((pl.col("open_time_us") // interval_us) * interval_us).alias("bar_open_us"))
        .group_by("bar_open_us")
        .agg(
            pl.col("symbol").first(),
            pl.lit(timeframe).alias("tf"),
            pl.col("source_period").first(),
            pl.col("source_zip").first(),
            pl.col("bar_open_us").first().alias("open_time_us"),
            pl.col("open").first().alias("open"),
            pl.col("high").max().alias("high"),
            pl.col("low").min().alias("low"),
            pl.col("close").last().alias("close"),
            pl.col("volume").sum().alias("volume"),
            pl.col("close_time_us").max().alias("close_time_us"),
            pl.col("quote_volume").sum().alias("quote_volume"),
            pl.col("trade_count").sum().alias("trade_count"),
            pl.col("taker_buy_base_volume").sum().alias("taker_buy_base_volume"),
            pl.col("taker_buy_quote_volume").sum().alias("taker_buy_quote_volume"),
        )
        .sort("open_time_us")
        .collect()
    )


if __name__ == "__main__":
    main()
