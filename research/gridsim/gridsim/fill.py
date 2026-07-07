from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass(slots=True)
class Fill:
    fill_id: int
    order_id: int
    position_id: str
    side: str
    qty: float
    price: float
    fee: float
    liquidity: str
    ts: int

    def to_row(self) -> dict[str, object]:
        return asdict(self)
