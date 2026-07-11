from __future__ import annotations

from calendar import monthrange
from dataclasses import dataclass
from datetime import date
import re


@dataclass(frozen=True, slots=True)
class DateRange:
    name: str
    start: str
    end: str
    description: str = ""
    source: str = "registry"


REGISTRY: tuple[DateRange, ...] = (
    DateRange("2020-Q4-BTC-CLASSIC-BULL", "2020-10-01", "2020-12-31", "BTC classic bull after 2020 accumulation"),
    DateRange("2021-Q1-BTC-VOLATILE-BULL", "2021-01-01", "2021-03-31", "BTC strong but choppy bull run"),
    DateRange("2024-Q1-BTC-MODERN-BULL", "2024-01-01", "2024-03-31", "BTC ETF-era bull move"),
    DateRange("2021-Q2-BTC-CRASH", "2021-04-01", "2021-06-30", "BTC classic 2021 crash quarter"),
    DateRange("2022-Q2-BTC-BLACK-SWAN-BEAR", "2022-04-01", "2022-06-30", "BTC severe 2022 deleveraging quarter"),
    DateRange("2025-Q4-BTC-RECENT-BEAR", "2025-10-01", "2025-12-31", "BTC newer bearish quarter"),
)

ALIASES = {
    "BTC-2020-CLASSIC-BULL": "2020-Q4-BTC-CLASSIC-BULL",
    "BTC-2021-VOLATILE-BULL": "2021-Q1-BTC-VOLATILE-BULL",
    "BTC-2024-MODERN-BULL": "2024-Q1-BTC-MODERN-BULL",
    "BTC-2021-CRASH": "2021-Q2-BTC-CRASH",
    "BTC-2022-BLACK-SWAN-CRASH": "2022-Q2-BTC-BLACK-SWAN-BEAR",
    "BTC-2022-BLACK-SWAN-BEAR": "2022-Q2-BTC-BLACK-SWAN-BEAR",
    "BTC-2025-RECENT-BEAR": "2025-Q4-BTC-RECENT-BEAR",
}

MONTHS = {
    "JAN": 1,
    "FEB": 2,
    "MAR": 3,
    "APR": 4,
    "MAY": 5,
    "JUN": 6,
    "JUL": 7,
    "AUG": 8,
    "SEP": 9,
    "OCT": 10,
    "NOV": 11,
    "DEC": 12,
}


def list() -> list[str]:
    return sorted(row.name for row in REGISTRY)


def ranges() -> tuple[DateRange, ...]:
    return REGISTRY


def startend(name: str) -> tuple[str, str]:
    row = resolve(name)
    return row.start, row.end


def resolve(name: str) -> DateRange:
    key = normalize(name)
    rows = {row.name: row for row in REGISTRY}
    key = ALIASES.get(key, key)
    if key in rows:
        return rows[key]
    calendar = _calendar_range(key)
    if calendar is not None:
        return calendar
    raise KeyError(f"unknown date range: {name}")


def normalize(name: str) -> str:
    text = name.strip().upper().replace("_", "-")
    text = re.sub(r"\s+", "-", text)
    text = re.sub(r"-+", "-", text)
    return text


def _calendar_range(name: str) -> DateRange | None:
    parts = name.split("-")
    if not parts or not re.fullmatch(r"\d{4}", parts[0]):
        return None
    year = int(parts[0])
    token = parts[-1]
    if len(parts) == 1:
        return DateRange(name, f"{year:04d}-01-01", f"{year:04d}-12-31", source="calendar")
    if re.fullmatch(r"Q[1-4]", token):
        quarter = int(token[1])
        month = (quarter - 1) * 3 + 1
        return _month_span(name, year, month, month + 2)
    if token in {"H1", "H2"}:
        month = 1 if token == "H1" else 7
        return _month_span(name, year, month, month + 5)
    if len(parts) == 2 and token in MONTHS:
        month = MONTHS[token]
        return _month_span(name, year, month, month)
    if len(parts) == 2 and re.fullmatch(r"\d{2}", token):
        month = int(token)
        if 1 <= month <= 12:
            return _month_span(name, year, month, month)
    return None


def _month_span(name: str, year: int, first_month: int, last_month: int) -> DateRange:
    last_day = monthrange(year, last_month)[1]
    return DateRange(name, f"{year:04d}-{first_month:02d}-01", f"{year:04d}-{last_month:02d}-{last_day:02d}", source="calendar")


def validate_date(start: str, end: str) -> None:
    start_date = date.fromisoformat(start)
    end_date = date.fromisoformat(end)
    if start_date > end_date:
        raise RuntimeError(f"date range start after end: {start} > {end}")
