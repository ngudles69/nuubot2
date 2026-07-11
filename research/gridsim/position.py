from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass(slots=True)
class Position:
    position_id: str
    side: str
    level: int
    qty: float = 0.0
    cash: float = 0.0
    status: str = "open"
    opened_at: int | None = None
    closed_at: int | None = None
    trade_failure_reason: str = ""

    def apply_fill(self, side: str, qty: float, price: float, fee: float, ts: int) -> None:
        if self.opened_at is None:
            self.opened_at = ts
        if side == "buy":
            self.qty += qty
            self.cash -= qty * price + fee
        elif side == "sell":
            self.qty -= qty
            self.cash += qty * price - fee
        else:
            raise RuntimeError(f"unsupported side: {side}")
        if round(self.qty, 8) == 0:
            self.qty = 0.0
            self.status = "closed"
            self.closed_at = ts

    @property
    def realized_pnl(self) -> float:
        return self.cash if self.status == "closed" else 0.0

    def to_row(self) -> dict[str, object]:
        row = asdict(self)
        row["realized_pnl"] = self.realized_pnl
        return row
