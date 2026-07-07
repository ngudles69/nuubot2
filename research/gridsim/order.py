from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass(slots=True)
class Order:
    order_id: int
    position_id: str
    role: str
    side: str
    order_type: str
    level: int
    qty: float
    price: float
    status: str = "open"

    def fill(self) -> None:
        if self.status != "open":
            raise RuntimeError(f"cannot fill {self.status} order")
        self.status = "filled"

    def cancel(self) -> None:
        if self.status == "open":
            self.status = "canceled"

    def to_row(self) -> dict[str, object]:
        return asdict(self)
