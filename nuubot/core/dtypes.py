"""Shared dataclasses, enums, and typed records."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class BarOpenEvent:
    current_open_ts_us: int
    current_open_price: float
    current_bar: dict[str, Any]
    previous_closed_bar: dict[str, Any]
