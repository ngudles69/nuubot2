from __future__ import annotations

from dataclasses import dataclass, field

from gridsim.account import Account
from gridsim.fill import Fill
from gridsim.order import Order
from gridsim.position import Position


@dataclass(slots=True)
class Ledger:
    account: Account
    orders: list[Order] = field(default_factory=list)
    fills: list[Fill] = field(default_factory=list)
    positions: dict[str, Position] = field(default_factory=dict)
    next_order_id: int = 1
    next_fill_id: int = 1

    def order(self, position_id: str, role: str, side: str, order_type: str, level: int, qty: float, price: float) -> Order:
        item = Order(self.next_order_id, position_id, role, side, order_type, level, qty, price)
        self.next_order_id += 1
        self.orders.append(item)
        return item

    def fill(self, order: Order, ts: int, price: float, liquidity: str) -> Fill:
        order.fill()
        fill_price = self.account.fill_price(order.side, price)
        fee = self.account.fee(order.qty * fill_price, liquidity)
        item = Fill(self.next_fill_id, order.order_id, order.position_id, order.side, order.qty, fill_price, fee, liquidity, ts)
        self.next_fill_id += 1
        self.fills.append(item)
        position = self.positions.setdefault(order.position_id, Position(order.position_id, position_side(order.position_id), order.level))
        position.apply_fill(order.side, order.qty, fill_price, fee, ts)
        return item

    def cancel_open_orders(self) -> None:
        for order in self.orders:
            order.cancel()

    def open_positions(self) -> list[Position]:
        return [position for position in self.positions.values() if position.status == "open" and round(position.qty, 8) != 0]

    def realized_pnl(self) -> float:
        return sum(position.realized_pnl for position in self.positions.values())


def position_side(position_id: str) -> str:
    if ":short:" in position_id:
        return "short"
    return "long"
