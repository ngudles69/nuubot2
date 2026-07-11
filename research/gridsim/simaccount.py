from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from .config import Event
from .fill import Fill
from .order import Order


FillCallback = Callable[[Any, Order, Fill], None]


@dataclass(slots=True)
class SimOpenOrder:
    executor: Any
    order: Order
    trigger_price: float | None = None


class SimAccount:
    """Account-owned deterministic simulator that writes through to ledgers."""

    def __init__(self) -> None:
        self.open_orders: list[SimOpenOrder] = []
        self.current_quote: Event | None = None

    def set_quote(self, quote: Event) -> None:
        self.current_quote = quote

    def place_order(
        self,
        executor: Any,
        *,
        position_id: str,
        role: str,
        side: str,
        order_type: str,
        level: int,
        qty: float,
        price: float,
        ts: int | None = None,
        trigger_price: float | None = None,
        min_notional: float = 0.0,
        fill_callback: FillCallback | None = None,
    ) -> Order:
        order = executor.ledger.order(position_id, role, side, order_type, level, qty, price)
        observed_ts = ts if ts is not None else self.current_ts()
        notional = abs(qty * price)
        if qty <= 0 or price <= 0 or (min_notional > 0 and notional < min_notional):
            order.status = "rejected"
            executor.events.append(
                {
                    "kind": "order_rejected",
                    "ts": observed_ts,
                    "position_id": position_id,
                    "role": role,
                    "side": side,
                    "order_type": order_type,
                    "qty": qty,
                    "price": price,
                    "notional": notional,
                    "min_notional": min_notional,
                }
            )
            return order
        sim_order = SimOpenOrder(executor, order, trigger_price)
        if order_type == "market":
            self.fill_open_order(sim_order, observed_ts, self.market_price(side, price), "taker", fill_callback)
            return order
        self.open_orders.append(sim_order)
        return order

    def process_quote(self, quote: Event, fill_callback: FillCallback | None = None) -> None:
        self.set_quote(quote)
        snapshot = list(self.open_orders)
        for sim_order in snapshot:
            if sim_order not in self.open_orders or sim_order.order.status != "open":
                continue
            if not self.crosses(sim_order, quote):
                continue
            self.open_orders.remove(sim_order)
            price = self.crossed_fill_price(sim_order, quote)
            liquidity = "maker" if sim_order.order.order_type == "limit" else "taker"
            self.fill_open_order(sim_order, quote.ts, price, liquidity, fill_callback)

    def fill_existing_order(
        self,
        executor: Any,
        order: Order,
        ts: int,
        price: float,
        liquidity: str,
        fill_callback: FillCallback | None = None,
    ) -> Fill | None:
        if order.status != "open":
            return None
        self.remove_open_order(order)
        fill = executor.ledger.fill(order, ts, price, liquidity)
        if fill_callback is not None:
            fill_callback(executor, order, fill)
        return fill

    def cancel_open_orders(self, executor: Any | None = None) -> None:
        remaining: list[SimOpenOrder] = []
        for sim_order in self.open_orders:
            if executor is None or sim_order.executor is executor:
                sim_order.order.cancel()
            else:
                remaining.append(sim_order)
        self.open_orders = remaining

    def fill_open_order(
        self,
        sim_order: SimOpenOrder,
        ts: int,
        price: float,
        liquidity: str,
        fill_callback: FillCallback | None,
    ) -> Fill | None:
        if sim_order.order.status != "open":
            return None
        fill = sim_order.executor.ledger.fill(sim_order.order, ts, price, liquidity)
        if fill_callback is not None:
            fill_callback(sim_order.executor, sim_order.order, fill)
        return fill

    def remove_open_order(self, order: Order) -> None:
        self.open_orders = [sim_order for sim_order in self.open_orders if sim_order.order is not order]

    def crosses(self, sim_order: SimOpenOrder, quote: Event) -> bool:
        order = sim_order.order
        if order.order_type == "limit":
            return quote.ask <= order.price if order.side == "buy" else quote.bid >= order.price
        if order.order_type in {"stop", "trigger"}:
            trigger = sim_order.trigger_price if sim_order.trigger_price is not None else order.price
            return quote.ask >= trigger if order.side == "buy" else quote.bid <= trigger
        return False

    def crossed_fill_price(self, sim_order: SimOpenOrder, quote: Event) -> float:
        order = sim_order.order
        if order.order_type == "limit":
            return order.price
        return quote.ask if order.side == "buy" else quote.bid

    def market_price(self, side: str, fallback: float) -> float:
        quote = self.current_quote
        if quote is None:
            return fallback
        return quote.ask if side == "buy" else quote.bid

    def current_ts(self) -> int:
        return int(self.current_quote.ts) if self.current_quote is not None else 0
