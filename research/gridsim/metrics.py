from __future__ import annotations

YEAR_SECONDS = 365 * 24 * 60 * 60


def net_profit_pct(net_profit: float, basis: float) -> float | None:
    return None if basis <= 0 else net_profit / basis * 100


def duration_seconds(start_ts: int, stop_ts: int) -> float:
    return max(0.0, (stop_ts - start_ts) / 1000)


def simple_apr_pct(return_pct: float | None, seconds: float) -> float | None:
    if return_pct is None or seconds <= 0:
        return None
    return return_pct * YEAR_SECONDS / seconds


def rounded(value: float | None, digits: int = 8) -> float | None:
    return None if value is None else round(value, digits)
