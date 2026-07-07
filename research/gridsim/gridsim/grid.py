from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class GridConfig:
    side: str
    entry_price: float
    investment: float
    upper_pct: float
    lower_pct: float
    levels: int


@dataclass(frozen=True, slots=True)
class GridPlan:
    side: str
    upper: float
    lower: float
    levels: tuple[float, ...]
    current_level: int
    per_level_notional: float


def build_grid(config: GridConfig) -> GridPlan:
    if config.side not in {"long", "short"}:
        raise RuntimeError("grid side must be long or short")
    if config.entry_price <= 0:
        raise RuntimeError("entry_price must be > 0")
    if config.investment <= 0:
        raise RuntimeError("investment must be > 0")
    if config.upper_pct <= 0 or config.lower_pct <= 0:
        raise RuntimeError("grid bounds must be > 0")
    if config.levels < 3:
        raise RuntimeError("grid levels must be >= 3")
    upper = config.entry_price * (1 + config.upper_pct / 100)
    lower = config.entry_price * (1 - config.lower_pct / 100)
    if lower <= 0 or lower >= upper:
        raise RuntimeError("grid bounds are invalid")
    step = (upper - lower) / (config.levels - 1)
    levels = tuple(lower + step * index for index in range(config.levels))
    current = min(range(len(levels)), key=lambda index: abs(levels[index] - config.entry_price))
    return GridPlan(config.side, upper, lower, levels, current, config.investment / (config.levels - 2))
