from __future__ import annotations

from datetime import UTC, datetime
from typing import Any


def chart_time(ts: int) -> str:
    if ts >= 1_000_000_000_000_000_000:
        return datetime.fromtimestamp(ts / 1_000_000_000, UTC).strftime("%Y-%m-%d %H:%M:%S")
    if ts >= 1_000_000_000_000_000:
        return datetime.fromtimestamp(ts / 1_000_000, UTC).strftime("%Y-%m-%d %H:%M:%S")
    if ts >= 1_000_000_000_000:
        return datetime.fromtimestamp(ts / 1_000, UTC).strftime("%Y-%m-%d %H:%M:%S")
    if ts >= 1_000_000_000:
        return datetime.fromtimestamp(ts, UTC).strftime("%Y-%m-%d %H:%M:%S")
    return f"t{ts}"


def line_item(name: str, data: list[Any], *, style_name: str = "", smooth: bool = False) -> dict[str, Any]:
    item: dict[str, Any] = {"kind": "line", "name": name, "data": data, "smooth": smooth}
    if style_name:
        item["style_name"] = style_name
    return item


def marker_item(name: str, markers: list[dict[str, Any]], marker_kind: str, style_name: str) -> dict[str, Any]:
    return {
        "kind": "marker",
        "name": name,
        "style_name": style_name,
        "data": [row for row in markers if row["kind"] == marker_kind],
    }


def box_points(start_index: int, end_index: int, lower: float, upper: float) -> list[list[float]]:
    return [[start_index, lower], [end_index, lower], [end_index, upper], [start_index, upper], [start_index, lower]]


def bucket_index(values: list[int], target: int) -> int:
    if not values:
        return 0
    for index, value in enumerate(values):
        if value >= target:
            return index
    return len(values) - 1
