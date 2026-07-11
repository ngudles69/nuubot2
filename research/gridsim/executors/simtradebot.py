from __future__ import annotations

from typing import Any

from ..executor_validation import validate_executor_params


KIND = "simtradebot"


def validate_params(raw: dict[str, Any]) -> None:
    validate_executor_params(raw)
