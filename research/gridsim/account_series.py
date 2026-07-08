from __future__ import annotations

from typing import Any


def account_series(rows: list[dict[str, Any]], starting_equity: float, ledger: Any) -> dict[str, list[float]]:
    return {
        "balance": balance_series(rows, starting_equity, list(ledger.positions.values())),
        "equity": equity_series(rows, starting_equity, ledger.fills, ledger.account),
    }


def balance_series(rows: list[dict[str, Any]], starting_equity: float, positions: list[Any]) -> list[float]:
    closed = sorted(
        [position for position in positions if position.status == "closed" and position.closed_at is not None],
        key=lambda position: int(position.closed_at or 0),
    )
    values = []
    realized = 0.0
    position_index = 0
    for row in rows:
        ts = int(row["ts"])
        while position_index < len(closed) and int(closed[position_index].closed_at or 0) <= ts:
            realized += float(closed[position_index].realized_pnl)
            position_index += 1
        values.append(round(starting_equity + realized, 8))
    return values


def equity_series(rows: list[dict[str, Any]], starting_equity: float, fills: list[Any], account: Any) -> list[float]:
    ordered = sorted(fills, key=lambda fill: fill.ts)
    states: dict[str, tuple[float, float]] = {}
    values = []
    fill_index = 0
    realized = 0.0
    for row in rows:
        while fill_index < len(ordered) and ordered[fill_index].ts <= int(row["ts"]):
            fill = ordered[fill_index]
            qty, cash = states.get(fill.position_id, (0.0, 0.0))
            if fill.side == "buy":
                qty += fill.qty
                cash -= fill.qty * fill.price + fill.fee
            else:
                qty -= fill.qty
                cash += fill.qty * fill.price - fill.fee
            if round(qty, 8) == 0:
                realized += cash
                states.pop(fill.position_id, None)
            else:
                states[fill.position_id] = (qty, cash)
            fill_index += 1
        pnl = sum(mark_to_market_pnl(row, qty, cash, account) for qty, cash in states.values())
        values.append(round(starting_equity + realized + pnl, 8))
    return values


def mark_to_market_pnl(row: dict[str, Any], qty: float, cash: float, account: Any) -> float:
    if qty > 0:
        price = account.fill_price("sell", float(row.get("bid", row["close"])))
        return cash + qty * price - account.fee(qty * price, "taker")
    if qty < 0:
        price = account.fill_price("buy", float(row.get("ask", row["close"])))
        return cash + qty * price - account.fee(abs(qty) * price, "taker")
    return cash
