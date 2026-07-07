from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class Account:
    name: str
    starting_equity: float
    maker_fee_pct: float
    taker_fee_pct: float
    slippage_pct: float = 0.0
    leverage: float = 1.0
    allocated_notional: float = 0.0

    def reserve(self, notional: float) -> None:
        if notional <= 0:
            raise RuntimeError("notional must be > 0")
        if self.leverage <= 0:
            raise RuntimeError("leverage must be > 0")
        if self.allocated_notional + notional > self.starting_equity * self.leverage:
            raise RuntimeError("account cannot allocate more notional than equity * leverage")
        self.allocated_notional += notional

    def fee(self, notional: float, liquidity: str) -> float:
        pct = self.taker_fee_pct if liquidity == "taker" else self.maker_fee_pct
        return notional * pct / 100

    def fill_price(self, side: str, price: float) -> float:
        slip = self.slippage_pct / 100
        if side == "buy":
            return price * (1 + slip)
        if side == "sell":
            return price * (1 - slip)
        raise RuntimeError(f"unsupported side: {side}")
