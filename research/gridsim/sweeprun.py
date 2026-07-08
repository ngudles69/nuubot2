from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import shutil
from time import perf_counter
from typing import Any

from .config import load_bot_config
from .report import write_result
from .runner import ManualGridRunner


@dataclass(frozen=True, slots=True)
class SweeprunSpec:
    sweep_id: int
    run_no: int
    run_id: str
    config_path: Path
    run_dir: Path
    db_path: Path


class SweeprunRunner:
    def run(self, spec: SweeprunSpec) -> dict[str, Any]:
        cleanup_sweeprun(spec)
        started = perf_counter()
        config = load_bot_config(spec.config_path)
        output = ManualGridRunner(config).run()
        result = write_result(
            spec.run_dir,
            spec.config_path,
            output,
            ["gridsim", "sweeprun", "run", str(spec.sweep_id), str(spec.run_no)],
            perf_counter() - started,
            config_file=spec.config_path.name,
        )
        from .botmanager import BotManager

        manager = BotManager(spec.db_path, spec.run_dir.parent)
        manager.init_db()
        manager.store_ledger(spec.run_no, str(spec.run_dir), output)
        return result


def cleanup_sweeprun(spec: SweeprunSpec) -> None:
    spec.run_dir.mkdir(parents=True, exist_ok=True)
    for path in spec.run_dir.iterdir():
        if path.resolve() == spec.config_path.resolve():
            continue
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()
