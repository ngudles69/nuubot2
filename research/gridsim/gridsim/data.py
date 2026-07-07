from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import struct

import duckdb

from gridsim.config import Event


@dataclass(frozen=True, slots=True)
class DataConfig:
    source: str
    data_root: Path
    timeframe: str


def load_events(symbol: str, start: str, end: str, side: str, data: DataConfig) -> tuple[Event, ...]:
    if data.source != "nautilus_quotes":
        raise RuntimeError(f"unsupported data source: {data.source}")
    quotes = load_nautilus_quotes(symbol, start, end, data)
    if not quotes:
        raise RuntimeError(f"no quotes loaded for {symbol} {start} -> {end}")
    return (Event("signal", quotes[0].ts - 1, side=side, signal_id=f"{symbol}:{start}:{side}"), *quotes)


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


def parse_date_ns(value: str) -> int:
    dt = datetime.fromisoformat(value).replace(tzinfo=timezone.utc)
    return int(dt.timestamp() * 1_000_000_000)


def decode_price(value: bytes) -> float:
    return struct.unpack("<q", value)[0] / 1_000_000_000
