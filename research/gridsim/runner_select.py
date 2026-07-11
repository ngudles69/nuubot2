from __future__ import annotations

from .config import BotConfig
from .executor_registry import runner_kind
from .runner import ManualGridRunner, RunOutput


def run_config(config: BotConfig) -> RunOutput:
    if runner_kind(str(config.raw["executor"]["executor_kind"])) == "sim":
        from .simrunner import SimRunner

        return SimRunner(config).run()
    return ManualGridRunner(config).run()
