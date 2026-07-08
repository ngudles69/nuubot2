"""Simple one-entry one-exit trade executor decisions."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class TradeExecutorConfig:
    risk_pct: float = 2.0
    tp_atr: float = 1.0
    sl_atr: float = 1.0 / 3.0
    min_notional: float = 10.0


@dataclass(frozen=True)
class TradePlan:
    side: str
    signal_id: str
    signal_ts_us: int | None
    entry_price: float
    notional: float
    tp_price: float
    sl_price: float


class TradeExecutor:
    def __init__(self, config: TradeExecutorConfig) -> None:
        self.config = config

    def entry_plan(self, signal: dict[str, Any] | None, entry_price: float, cash: float) -> TradePlan | None:
        if signal is None:
            return None
        side = signal.get("side", "")
        if side not in {"long", "short"}:
            return None
        atr_value = signal.get("atr_regime")
        if atr_value is None:
            return None
        atr = float(atr_value)
        if atr <= 0:
            return None
        notional = max(cash * self.config.risk_pct / 100, self.config.min_notional)
        if side == "long":
            tp_price = entry_price + atr * self.config.tp_atr
            sl_price = entry_price - atr * self.config.sl_atr
        else:
            tp_price = entry_price - atr * self.config.tp_atr
            sl_price = entry_price + atr * self.config.sl_atr
        return TradePlan(
            side=side,
            signal_id=str(signal.get("signal_id") or ""),
            signal_ts_us=int(signal["signal_ts_us"]) if signal.get("signal_ts_us") is not None else None,
            entry_price=entry_price,
            notional=notional,
            tp_price=tp_price,
            sl_price=sl_price,
        )

    def exit_reason(self, side: str, high: float, low: float, tp_price: float, sl_price: float) -> str:
        if side == "long":
            if high >= tp_price:
                return "tp"
            if low <= sl_price:
                return "sl"
        elif side == "short":
            if low <= tp_price:
                return "tp"
            if high >= sl_price:
                return "sl"
        return ""
