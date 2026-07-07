"""Plain grid executor decisions."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class GridExecutorConfig:
    investment: float
    upper_pct: float
    lower_pct: float
    levels: int
    reserve_pct: float = 0.0


@dataclass(frozen=True)
class GridPlan:
    side: str
    upper: float
    lower: float
    levels: tuple[float, ...]
    current_level: int
    per_level_notional: float


class GridExecutor:
    def __init__(self, config: GridExecutorConfig) -> None:
        if config.investment <= 0:
            raise RuntimeError("grid investment must be > 0")
        if config.upper_pct <= 0:
            raise RuntimeError("grid upper_pct must be > 0")
        if config.lower_pct <= 0:
            raise RuntimeError("grid lower_pct must be > 0")
        if config.levels < 3:
            raise RuntimeError("grid levels must be >= 3")
        if config.reserve_pct < 0 or config.reserve_pct >= 100:
            raise RuntimeError("grid reserve_pct must be >= 0 and < 100")
        self.config = config

    def start_plan(self, side: str, entry_price: float) -> GridPlan:
        if side not in {"long", "short"}:
            raise RuntimeError("grid side must be long or short")
        if entry_price <= 0:
            raise RuntimeError("grid entry_price must be > 0")
        upper = entry_price * (1 + self.config.upper_pct / 100)
        lower = entry_price * (1 - self.config.lower_pct / 100)
        if lower <= 0 or lower >= upper:
            raise RuntimeError("grid lower/upper bounds are invalid")
        step = (upper - lower) / (self.config.levels - 1)
        levels = tuple(lower + step * index for index in range(self.config.levels))
        current_level = min(range(len(levels)), key=lambda index: abs(levels[index] - entry_price))
        return GridPlan(
            side=side,
            upper=upper,
            lower=lower,
            levels=levels,
            current_level=current_level,
            per_level_notional=self.config.investment * (1 - self.config.reserve_pct / 100) / (self.config.levels - 2),
        )
