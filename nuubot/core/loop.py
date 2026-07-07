"""Runtime loop helpers shared by backtest and live adapters."""

from __future__ import annotations

from typing import Any

from nuubot.core.dtypes import BarOpenEvent


def bar_open_event(current_bar: dict[str, Any], previous_closed_bar: dict[str, Any] | None, interval_us: int) -> BarOpenEvent | None:
    if previous_closed_bar is None:
        return None
    return BarOpenEvent(
        current_open_ts_us=int(current_bar["open_time_us"]),
        current_open_price=float(current_bar["open"]),
        current_bar=current_bar,
        previous_closed_bar=previous_closed_bar,
    )
