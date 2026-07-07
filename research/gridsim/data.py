from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import struct

import duckdb

from .config import Event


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
        return (Event("signal", signal_ts, side=side, signal_id=f"{symbol}:{start}:{side}", signal_bar_ts=signal_ts), *quotes)
    return quotes


def load_nautilus_quotes(symbol: str, start: str, end: str, data: DataConfig) -> tuple[Event, ...]:
    folder = data.data_root / "nautilus" / "quotes" / symbol / data.timeframe / "data" / "quote_tick" / f"{symbol}.BINANCE"
    files = sorted(str(path) for path in folder.glob("*.parquet"))
    if not files:
        raise FileNotFoundError(f"no parquet files under {folder}")
    start_ns = parse_date_ns(start)
    end_ns = parse_date_ns(end)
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
    files = kline_files(folder, symbol, start, end)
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
        [bucket_us, bucket_us, [str(path) for path in files], parse_date_us(start), parse_date_us(end)],
    ).fetchall()
    return {int(ts): float(volume or 0.0) for ts, volume in rows}


def kline_files(folder: Path, symbol: str, start: str, end: str) -> list[Path]:
    try:
        current = datetime.fromisoformat(start).replace(day=1, tzinfo=timezone.utc)
        last = datetime.fromisoformat(end).replace(day=1, tzinfo=timezone.utc)
    except ValueError:
        return []
    files: list[Path] = []
    while current <= last:
        path = folder / f"{symbol}-1s-{current:%Y-%m}.parquet"
        if path.exists():
            files.append(path)
        year = current.year + (current.month // 12)
        month = current.month % 12 + 1
        current = current.replace(year=year, month=month)
    return files


def parse_date_us(value: str) -> int:
    dt = datetime.fromisoformat(value).replace(tzinfo=timezone.utc)
    return int(dt.timestamp() * 1_000_000)


def parse_date_ns(value: str) -> int:
    dt = datetime.fromisoformat(value).replace(tzinfo=timezone.utc)
    return int(dt.timestamp() * 1_000_000_000)


def decode_price(value: bytes) -> float:
    return struct.unpack("<q", value)[0] / 1_000_000_000
