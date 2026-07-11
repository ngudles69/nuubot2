from __future__ import annotations

import argparse
import re
import shutil
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter
from typing import Callable

import pandas as pd
import polars as pl
from nautilus_trader.persistence.catalog import ParquetDataCatalog
from nautilus_trader.persistence.wranglers import QuoteTickDataWrangler
from nautilus_trader.test_kit.providers import TestInstrumentProvider


KLINE_PARQUET_RE = re.compile(
    r"^(?P<symbol>[A-Z0-9]+)-(?P<timeframe>(?:\d+mo|\d+[smhdw]))-(?P<period>\d{4}-\d{2}(?:-\d{2})?)\.parquet$"
)

SUPPORTED_INSTRUMENTS: dict[str, Callable[[], object]] = {
    "ADAUSDT": TestInstrumentProvider.adausdt_binance,
    "BTCUSDT": TestInstrumentProvider.btcusdt_binance,
    "ETHUSDT": TestInstrumentProvider.ethusdt_binance,
}


@dataclass(frozen=True, slots=True)
class KlineFile:
    path: Path
    symbol: str
    timeframe: str
    period_id: str


@dataclass(frozen=True, slots=True)
class GroupResult:
    symbol: str
    timeframe: str
    status: str
    files: int
    rows: int
    output_dir: Path
    elapsed_seconds: float


def main() -> None:
    started = perf_counter()
    args = parse_args()
    input_folder = args.input_folder.resolve()
    output_folder = args.output_folder.resolve()

    if not input_folder.exists():
        raise SystemExit(f"input folder not found: {input_folder}")
    if not input_folder.is_dir():
        raise SystemExit(f"input path is not a folder: {input_folder}")

    symbols = normalize_filter(args.symbols, upper=True)
    timeframes = normalize_filter(args.timeframes)
    months = normalize_filter(args.months)

    groups = collect_groups(input_folder, symbols, timeframes, months)
    if not groups:
        raise SystemExit(f"no kline parquet files matched under {input_folder}")

    results: list[GroupResult] = []
    for (symbol, timeframe), files in sorted(groups.items()):
        results.append(
            convert_group(
                symbol=symbol,
                timeframe=timeframe,
                files=files,
                output_folder=output_folder,
                force=args.force,
                spread_bps=args.spread_bps,
                min_size=args.min_size,
                chunk_rows=args.chunk_rows,
            )
        )

    converted = sum(1 for result in results if result.status == "converted")
    skipped = sum(1 for result in results if result.status == "skipped")
    files = sum(result.files for result in results)
    rows = sum(result.rows for result in results)
    elapsed = perf_counter() - started
    print()
    print(
        "SUMMARY "
        f"converted={converted} skipped={skipped} groups={len(results)} files={files} "
        f"rows={rows} elapsed_seconds={elapsed:.3f}"
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Create Nautilus synthetic QuoteTick catalogs from normalized kline Parquet."
    )
    parser.add_argument("-i", "--input-folder", type=Path, required=True, help="Folder to scan recursively for kline Parquet files.")
    parser.add_argument("-o", "--output-folder", type=Path, required=True, help="Output root. Catalogs are written under <output>/<symbol>/<timeframe>/.")
    parser.add_argument("--symbol", "--symbols", dest="symbols", nargs="+", help="Optional symbol filter, e.g. BTCUSDT.")
    parser.add_argument("--timeframe", "--timeframes", dest="timeframes", nargs="+", help="Optional source timeframe filter, e.g. 1m 1h.")
    parser.add_argument("--month", "--months", dest="months", nargs="+", help="Optional month filter like 2025-01. Matches filename period prefixes.")
    parser.add_argument("--spread-bps", type=float, default=1.0, help="Synthetic bid/ask spread in basis points.")
    parser.add_argument("--min-size", type=float, default=0.000001, help="Minimum bid/ask size.")
    parser.add_argument("--chunk-rows", type=int, default=250_000, help="Maximum kline rows to process per write chunk.")
    parser.add_argument("--force", "--overwrite", dest="force", action="store_true", help="Delete and rebuild existing quote catalogs.")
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


def collect_groups(
    input_folder: Path,
    symbols: set[str],
    timeframes: set[str],
    months: set[str],
) -> dict[tuple[str, str], list[KlineFile]]:
    groups: dict[tuple[str, str], list[KlineFile]] = defaultdict(list)
    for path in sorted(input_folder.rglob("*.parquet")):
        match = KLINE_PARQUET_RE.match(path.name)
        if not match:
            continue
        symbol = match.group("symbol")
        timeframe = match.group("timeframe")
        period_id = match.group("period")
        if symbols and symbol not in symbols:
            continue
        if timeframes and timeframe not in timeframes:
            continue
        if months and not any(period_id.startswith(month) for month in months):
            continue
        groups[(symbol, timeframe)].append(KlineFile(path, symbol, timeframe, period_id))
    return groups


def convert_group(
    *,
    symbol: str,
    timeframe: str,
    files: list[KlineFile],
    output_folder: Path,
    force: bool,
    spread_bps: float,
    min_size: float,
    chunk_rows: int,
) -> GroupResult:
    started = perf_counter()
    out_dir = output_folder / symbol / timeframe
    if has_quote_parquet(out_dir, symbol) and not force:
        elapsed = perf_counter() - started
        print(f"SKIP {symbol} {timeframe} output_exists={out_dir}")
        return GroupResult(symbol, timeframe, "skipped", len(files), 0, out_dir, elapsed)

    instrument = instrument_for(symbol)
    prepare_output_dir(out_dir, output_folder, force)
    catalog = ParquetDataCatalog(str(out_dir.resolve()))
    catalog.write_data([instrument])
    wrangler = QuoteTickDataWrangler(instrument)

    rows = 0
    for kline_file in files:
        rows += convert_file(
            kline_file.path,
            catalog,
            wrangler,
            spread_bps=spread_bps,
            min_size=min_size,
            chunk_rows=chunk_rows,
        )

    elapsed = perf_counter() - started
    print(f"OK   {symbol} {timeframe} files={len(files)} rows={rows} elapsed_seconds={elapsed:.3f} out={out_dir}")
    return GroupResult(symbol, timeframe, "converted", len(files), rows, out_dir, elapsed)


def instrument_for(symbol: str) -> object:
    provider = SUPPORTED_INSTRUMENTS.get(symbol)
    if provider is None:
        supported = ", ".join(sorted(SUPPORTED_INSTRUMENTS))
        raise SystemExit(
            f"unsupported symbol for Nautilus quote conversion: {symbol}. "
            f"Add explicit instrument metadata before converting it. Supported: {supported}"
        )
    return provider()


def has_quote_parquet(out_dir: Path, symbol: str) -> bool:
    quote_dir = out_dir / "data" / "quote_tick" / f"{symbol}.BINANCE"
    return quote_dir.exists() and any(quote_dir.rglob("*.parquet"))


def prepare_output_dir(out_dir: Path, output_root: Path, force: bool) -> None:
    out_dir = out_dir.resolve()
    output_root = output_root.resolve()
    if force and out_dir.exists():
        if output_root != out_dir and output_root not in out_dir.parents:
            raise SystemExit(f"refusing to delete outside output root: {out_dir}")
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)


def convert_file(
    path: Path,
    catalog: ParquetDataCatalog,
    wrangler: QuoteTickDataWrangler,
    *,
    spread_bps: float,
    min_size: float,
    chunk_rows: int,
) -> int:
    total = pl.scan_parquet(str(path)).select(pl.len()).collect().item()
    written = 0
    for offset in range(0, total, chunk_rows):
        frame = (
            pl.scan_parquet(str(path))
            .select("close_time_us", "close", "volume")
            .sort("close_time_us")
            .slice(offset, chunk_rows)
            .collect()
        )
        written += write_quotes(catalog, wrangler, frame, spread_bps, min_size)
    return written


def write_quotes(
    catalog: ParquetDataCatalog,
    wrangler: QuoteTickDataWrangler,
    frame: pl.DataFrame,
    spread_bps: float,
    min_size: float,
) -> int:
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
