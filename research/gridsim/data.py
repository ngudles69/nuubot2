from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
import struct

import duckdb
import polars as pl

from .config import Event, entry_action

TIMEFRAME_US = {
    "1s": 1_000_000,
    "1m": 60_000_000,
    "3m": 180_000_000,
    "5m": 300_000_000,
    "15m": 900_000_000,
    "30m": 1_800_000_000,
    "1h": 3_600_000_000,
    "2h": 7_200_000_000,
    "4h": 14_400_000_000,
    "6h": 21_600_000_000,
    "8h": 28_800_000_000,
    "12h": 43_200_000_000,
    "1d": 86_400_000_000,
    "3d": 259_200_000_000,
    "1w": 604_800_000_000,
}


@dataclass(frozen=True, slots=True)
class DataConfig:
    source: str
    data_root: Path
    timeframe: str


def load_events(symbol: str, start: str, end: str, side: str, data: DataConfig, manual_signal: bool = True) -> tuple[Event, ...]:
    if data.source != "nautilus_quotes":
        raise RuntimeError(f"unsupported data source: {data.source}")
    quotes = load_nautilus_quotes(symbol, start, end, data)
    if not quotes:
        raise RuntimeError(f"no quotes loaded for {symbol} {start} -> {end}")
    if manual_signal:
        signal_ts = quotes[0].ts - 1
        return (Event("signal", signal_ts, side=side, signal_id=f"{symbol}:{start}:{side}", signal_bar_ts=signal_ts, action=entry_action(side)), *quotes)
    return quotes


def load_nautilus_quotes(symbol: str, start: str, end: str, data: DataConfig) -> tuple[Event, ...]:
    folder = data.data_root / "nautilus" / "quotes" / symbol / data.timeframe / "data" / "quote_tick" / f"{symbol}.BINANCE"
    files = sorted(str(path) for path in folder.glob("*.parquet"))
    if not files:
        raise FileNotFoundError(f"no parquet files under {folder}")
    start_ns = parse_date_ns(start)
    end_ns = parse_end_ns(end)
    rows = duckdb.connect().execute(
        """
        select bid_price, ask_price, ts_event
        from read_parquet(?)
        where ts_event >= ? and ts_event < ?
        order by ts_event
        """,
        [files, start_ns, end_ns],
    ).fetchall()
    return tuple(Event("quote", ts=ts // 1_000_000, bid=decode_price(bid), ask=decode_price(ask)) for bid, ask, ts in rows)


def load_kline_volumes(symbol: str, start: str, end: str, data: DataConfig, bucket_ms: int) -> dict[int, float]:
    if bucket_ms <= 0:
        return {}
    folder = data.data_root / "parquet" / symbol / "1s"
    files = kline_files(folder, symbol, start, end, "1s")
    if not files:
        return {}
    bucket_us = bucket_ms * 1000
    rows = duckdb.connect().execute(
        """
        select cast(floor(open_time_us / ?) * ? / 1000 as bigint) as ts, sum(volume) as volume
        from read_parquet(?)
        where open_time_us >= ? and open_time_us < ?
        group by 1
        order by 1
        """,
        [bucket_us, bucket_us, [str(path) for path in files], parse_date_us(start), parse_end_us(end)],
    ).fetchall()
    return {int(ts): float(volume or 0.0) for ts, volume in rows}


def load_kline_candles(symbol: str, start: str, end: str, data: DataConfig, timeframe: str) -> pl.DataFrame:
    folder = data.data_root / "parquet" / symbol / timeframe
    files = kline_files(folder, symbol, start, end, timeframe, require_complete=True)
    if not files:
        raise FileNotFoundError(f"no {timeframe} parquet files for {symbol} between {start} and {end}")
    rows = (
        pl.scan_parquet([str(path) for path in files])
        .select("open_time_us", "close_time_us", "open", "high", "low", "close", "volume")
        .filter((pl.col("open_time_us") >= parse_date_us(start)) & (pl.col("open_time_us") < parse_end_us(end)))
        .with_columns((pl.col("close_time_us") + 1).alias("event_ts_us"))
        .sort("open_time_us")
        .select("open_time_us", "close_time_us", "event_ts_us", "open", "high", "low", "close", "volume")
        .collect()
    )
    validate_kline_coverage(rows, symbol, start, end, timeframe)
    return rows


def kline_files(folder: Path, symbol: str, start: str, end: str, timeframe: str = "1s", require_complete: bool = False) -> list[Path]:
    try:
        months = month_starts(start, end)
    except ValueError:
        return []
    files: list[Path] = []
    missing: list[Path] = []
    for current in months:
        path = folder / f"{symbol}-{timeframe}-{current:%Y-%m}.parquet"
        if path.exists():
            files.append(path)
        else:
            missing.append(path)
    if require_complete and missing:
        paths = ", ".join(str(path) for path in missing)
        raise FileNotFoundError(f"missing {timeframe} parquet files for {symbol} between {start} and {end}: {paths}")
    return files


def month_starts(start: str, end: str) -> list[datetime]:
    start_dt = datetime.fromisoformat(start).replace(tzinfo=timezone.utc)
    end_dt = parse_end_datetime(end)
    if end_dt <= start_dt:
        return []
    current = start_dt.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    last_dt = end_dt - timedelta(microseconds=1)
    last = last_dt.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    months: list[datetime] = []
    while current <= last:
        months.append(current)
        year = current.year + (current.month // 12)
        month = current.month % 12 + 1
        current = current.replace(year=year, month=month)
    return months


def validate_kline_coverage(rows: pl.DataFrame, symbol: str, start: str, end: str, timeframe: str) -> None:
    if rows.is_empty():
        raise RuntimeError(f"no {timeframe} kline rows for {symbol} between {start} and {end}")
    end_us = parse_end_us(end)
    start_us = parse_date_us(start)
    if end_us <= start_us:
        return
    last_open_us = int(rows["open_time_us"].max())
    expected_last_open_us = end_us - timeframe_to_us(timeframe)
    if last_open_us < expected_last_open_us:
        raise RuntimeError(
            f"{timeframe} kline data for {symbol} ends at {format_us(last_open_us)} before config end {end}; "
            f"expected last bar at or after {format_us(expected_last_open_us)}"
        )


def timeframe_to_us(timeframe: str) -> int:
    value = TIMEFRAME_US.get(timeframe)
    if value is not None:
        return value
    raise ValueError(f"unsupported timeframe: {timeframe}")


def format_us(value: int) -> str:
    return datetime.fromtimestamp(value / 1_000_000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def parse_date_us(value: str) -> int:
    dt = parse_datetime(value)
    return int(dt.timestamp() * 1_000_000)


def parse_end_us(value: str) -> int:
    dt = parse_end_datetime(value)
    return int(dt.timestamp() * 1_000_000)


def parse_date_ns(value: str) -> int:
    dt = parse_datetime(value)
    return int(dt.timestamp() * 1_000_000_000)


def parse_end_ns(value: str) -> int:
    dt = parse_end_datetime(value)
    return int(dt.timestamp() * 1_000_000_000)


def parse_datetime(value: str) -> datetime:
    return datetime.fromisoformat(value).replace(tzinfo=timezone.utc)


def parse_end_datetime(value: str) -> datetime:
    dt = parse_datetime(value)
    if is_date_only(value):
        return dt + timedelta(days=1)
    return dt


def is_date_only(value: str) -> bool:
    return len(value) == 10 and value[4] == "-" and value[7] == "-"


def decode_price(value: bytes) -> float:
    if len(value) == 8:
        return struct.unpack("<q", value)[0] / 1_000_000_000
    if len(value) == 16:
        return int.from_bytes(value, "little", signed=True) / 10_000_000_000_000_000
    raise ValueError(f"unsupported Nautilus price encoding length: {len(value)} bytes")
