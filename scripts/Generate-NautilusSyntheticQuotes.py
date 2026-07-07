from __future__ import annotations

import argparse
import shutil
from pathlib import Path

import pandas as pd
import polars as pl
from nautilus_trader.persistence.catalog import ParquetDataCatalog
from nautilus_trader.persistence.wranglers import QuoteTickDataWrangler
from nautilus_trader.test_kit.providers import TestInstrumentProvider


TF_US = {
    "1s": 1_000_000,
    "10s": 10_000_000,
    "15s": 15_000_000,
    "1m": 60_000_000,
    "5m": 300_000_000,
}


def main() -> None:
    args = parse_args()
    source_dir = args.source_root / args.symbol / "1s"
    if not source_dir.exists():
        raise SystemExit(f"missing source directory: {source_dir}")

    instrument = instrument_for(args.symbol)
    for tf in args.timeframes:
        if tf not in TF_US:
            raise SystemExit(f"unsupported timeframe: {tf}")
        out_dir = args.output_root / args.symbol / tf
        prepare_output_dir(out_dir, args.output_root, args.overwrite)
        if has_parquet(out_dir) and not args.overwrite:
            print(f"SKIP {args.symbol} {tf} output_exists={out_dir}")
            continue
        convert_timeframe(
            source_files(source_dir, args.months),
            out_dir,
            instrument,
            tf,
            args.spread_bps,
            args.min_size,
            args.chunk_rows,
        )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Prepare Nautilus synthetic QuoteTick data from Binance kline Parquet.")
    parser.add_argument("--symbol", default="BTCUSDT")
    parser.add_argument("--source-root", type=Path, default=Path(r"C:\workspace\data\parquet"))
    parser.add_argument("--output-root", type=Path, default=Path(r"C:\workspace\data\nautilus\quotes"))
    parser.add_argument("--timeframes", nargs="+", default=["1s", "10s", "1m"])
    parser.add_argument("--months", nargs="*", help="Month filters like 2025-01. Omit to convert all source files.")
    parser.add_argument("--spread-bps", type=float, default=1.0)
    parser.add_argument("--min-size", type=float, default=0.000001)
    parser.add_argument("--chunk-rows", type=int, default=250_000)
    parser.add_argument("--overwrite", action="store_true")
    return parser.parse_args()


def instrument_for(symbol: str):
    if symbol == "BTCUSDT":
        return TestInstrumentProvider.btcusdt_binance()
    raise SystemExit(f"unsupported symbol for first converter: {symbol}")


def source_files(source_dir: Path, months: list[str] | None) -> list[Path]:
    files = sorted(source_dir.glob("*.parquet"))
    if months:
        wanted = set(months)
        files = [path for path in files if any(month in path.stem for month in wanted)]
    if not files:
        raise SystemExit(f"no source parquet files matched in {source_dir}")
    return files


def prepare_output_dir(out_dir: Path, output_root: Path, overwrite: bool) -> None:
    out_dir = out_dir.resolve()
    output_root = output_root.resolve()
    if overwrite and out_dir.exists():
        if output_root not in out_dir.parents:
            raise SystemExit(f"refusing to delete outside output root: {out_dir}")
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)


def has_parquet(path: Path) -> bool:
    return path.exists() and any(path.rglob("*.parquet"))


def convert_timeframe(files: list[Path], out_dir: Path, instrument, tf: str, spread_bps: float, min_size: float, chunk_rows: int) -> None:
    catalog = ParquetDataCatalog(str(out_dir.resolve()))
    catalog.write_data([instrument])
    wrangler = QuoteTickDataWrangler(instrument)
    written = 0
    for path in files:
        if tf == "1s":
            written += convert_1s_file(path, catalog, wrangler, spread_bps, min_size, chunk_rows)
        else:
            written += convert_derived_file(path, catalog, wrangler, tf, spread_bps, min_size)
    print(f"OK   {instrument.id.symbol.value} {tf} rows={written} out={out_dir}")


def convert_1s_file(path: Path, catalog: ParquetDataCatalog, wrangler: QuoteTickDataWrangler, spread_bps: float, min_size: float, chunk_rows: int) -> int:
    total = pl.scan_parquet(str(path)).select(pl.len()).collect().item()
    written = 0
    for offset in range(0, total, chunk_rows):
        frame = (
            pl.scan_parquet(str(path))
            .select("close_time_us", "close", "volume")
            .slice(offset, chunk_rows)
            .collect()
        )
        written += write_quotes(catalog, wrangler, frame, spread_bps, min_size)
    return written


def convert_derived_file(path: Path, catalog: ParquetDataCatalog, wrangler: QuoteTickDataWrangler, tf: str, spread_bps: float, min_size: float) -> int:
    interval_us = TF_US[tf]
    frame = (
        pl.scan_parquet(str(path))
        .with_columns(((pl.col("open_time_us") // interval_us) * interval_us).alias("bucket_us"))
        .group_by("bucket_us")
        .agg(
            pl.col("close").last().alias("close"),
            pl.col("volume").sum().alias("volume"),
            pl.col("close_time_us").max().alias("close_time_us"),
        )
        .sort("close_time_us")
        .collect()
    )
    return write_quotes(catalog, wrangler, frame, spread_bps, min_size)


def write_quotes(catalog: ParquetDataCatalog, wrangler: QuoteTickDataWrangler, frame: pl.DataFrame, spread_bps: float, min_size: float) -> int:
    if frame.is_empty():
        return 0
    half_spread = spread_bps / 20_000
    quotes = frame.with_columns(
        (pl.col("close") * (1 - half_spread)).alias("bid_price"),
        (pl.col("close") * (1 + half_spread)).alias("ask_price"),
        (pl.max_horizontal(pl.col("volume") / 2, pl.lit(min_size))).alias("bid_size"),
        (pl.max_horizontal(pl.col("volume") / 2, pl.lit(min_size))).alias("ask_size"),
    ).select("close_time_us", "bid_price", "ask_price", "bid_size", "ask_size")
    data = pd.DataFrame(
        {
            "bid_price": quotes["bid_price"].to_list(),
            "ask_price": quotes["ask_price"].to_list(),
            "bid_size": quotes["bid_size"].to_list(),
            "ask_size": quotes["ask_size"].to_list(),
        },
        index=pd.to_datetime(quotes["close_time_us"].to_list(), unit="us", utc=True),
    )
    ticks = wrangler.process(data)
    catalog.write_data(ticks)
    return len(ticks)


if __name__ == "__main__":
    main()

