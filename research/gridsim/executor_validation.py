from __future__ import annotations

from copy import deepcopy
from typing import Any

from .executor_registry import executor_family
from .executors import grid as grid_executor
from .executors import pbot as pbot_executor
from .executors import pyramidbot as pyramidbot_executor
from .executors import tradebot as tradebot_executor


def validate_executor_params(raw: dict[str, Any]) -> None:
    executor = raw.get("executor")
    if not isinstance(executor, dict):
        raise RuntimeError("missing [executor]")
    kind = executor.get("executor_kind")
    if not isinstance(kind, str):
        raise RuntimeError("missing executor_kind")
    family = executor_family(kind)
    validation_raw = deepcopy(raw)
    validation_raw["executor"]["executor_kind"] = family
    if family == "grid":
        grid_executor.validate_params(validation_raw)
    elif family == "pbot":
        pbot_executor.validate_params(validation_raw)
    elif family == "pyramidbot":
        pyramidbot_executor.validate_params(validation_raw)
    elif family == "tradebot":
        tradebot_executor.validate_params(validation_raw)
    else:
        raise RuntimeError(f"unsupported executor family: {family}")
