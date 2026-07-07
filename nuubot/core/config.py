"""Validated TOML config loading belongs here."""

from __future__ import annotations


DISPLAY_NAMES = {
    "emacross": "ema cross",
}


def bot_display_name(name: str | None, risk_kind: str, signal_kind: str, executor_kind: str) -> str:
    if name and name.strip():
        return name.strip()
    parts = [risk_kind, DISPLAY_NAMES.get(signal_kind, signal_kind), executor_kind, "bot"]
    return " ".join(part.strip() for part in parts if part and part.strip())
