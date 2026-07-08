from __future__ import annotations

from contextlib import closing
from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime
from concurrent.futures import ProcessPoolExecutor, as_completed
from itertools import product
import json
from pathlib import Path
import shutil
import sqlite3
from time import perf_counter
from typing import Any
import tomllib

from .config import SWEEP_CONFIG_ROOT, SWEEP_DB_PATH, SWEEPRUN_ROOT, validate_params
from .sweeprun import SweeprunRunner, SweeprunSpec


CREATE_SWEEP_SQL = """
create table if not exists sweep (
  sweep_id integer primary key,
  config_path text not null,
  doc text not null,
  status text not null,
  generated_count integer not null default 0,
  result_json text not null default '{}',
  error_text text,
  created_at text not null,
  updated_at text not null,
  started_at text,
  ended_at text
)
"""

CREATE_SWEEPRUN_SQL = """
create table if not exists sweeprun (
  sweep_id integer not null,
  run_no integer not null,
  run_id text not null,
  status text not null,
  config_path text not null,
  run_dir text not null,
  db_path text not null,
  result_json text not null default '{}',
  error_text text,
  created_at text not null,
  started_at text,
  ended_at text,
  primary key (sweep_id, run_no)
)
"""


@dataclass(frozen=True, slots=True)
class GeneratedSweeprun:
    spec: SweeprunSpec
    config: dict[str, Any]


class SweepManager:
    def __init__(
        self,
        db_path: Path = SWEEP_DB_PATH,
        sweep_config_root: Path = SWEEP_CONFIG_ROOT,
        sweeprun_root: Path = SWEEPRUN_ROOT,
    ) -> None:
        self.db_path = db_path
        self.sweep_config_root = sweep_config_root
        self.sweeprun_root = sweeprun_root

    def run(self, sweep_id: int, workers: int = 1) -> dict[str, Any]:
        workers = max(1, int(workers))
        self.init_db()
        config_path = self.config_path(sweep_id)
        raw = load_sweep_file(config_path)
        doc = str(raw["sweep"]["doc"]).strip()
        now = utc_now()
        started = perf_counter()
        self.upsert_sweep(sweep_id, config_path, doc, "running", now)
        try:
            self.cleanup_sweep(sweep_id)
            generated = list(expand_sweep(sweep_id, raw, self.sweeprun_root))
            self.insert_sweepruns(generated)
            results = self.run_generated(generated, workers)
        except Exception as exc:
            self.update_sweep(sweep_id, status="failed", ended_at=utc_now(), error_text=str(exc))
            raise
        result = {
            "sweep_id": sweep_id,
            "sweepruns": len(generated),
            "workers": workers,
            "timing_seconds": round(perf_counter() - started, 6),
            "results": results,
        }
        self.update_sweep(sweep_id, status="complete", generated_count=len(generated), ended_at=utc_now(), result_json=json_compact(result), error_text=None)
        return result

    def purge(self, sweep_id: int) -> dict[str, Any]:
        self.init_db()
        removed_dirs = self.cleanup_sweep(sweep_id)
        config_path = self.config_path(sweep_id)
        now = utc_now()
        with closing(self.connect()) as con:
            exists = con.execute("select 1 from sweep where sweep_id = ?", (sweep_id,)).fetchone()
        if exists is not None:
            self.update_sweep(sweep_id, status="purged", generated_count=0, ended_at=now, result_json="{}", error_text=None)
        return {"sweep_id": sweep_id, "removed_dirs": removed_dirs, "config_path": str(config_path)}

    def list(self) -> list[dict[str, Any]]:
        self.init_db()
        with closing(self.connect()) as con:
            return [dict(row) for row in con.execute("select sweep_id, status, generated_count, config_path, updated_at from sweep order by sweep_id")]

    def sweeprun_spec(self, sweep_id: int, run_no: int) -> SweeprunSpec:
        self.init_db()
        with closing(self.connect()) as con:
            row = con.execute(
                "select sweep_id, run_no, run_id, config_path, run_dir, db_path from sweeprun where sweep_id = ? and run_no = ?",
                (sweep_id, run_no),
            ).fetchone()
        if row is None:
            raise RuntimeError(f"sweeprun not found: {sweep_id}.{run_no}")
        return SweeprunSpec(
            int(row["sweep_id"]),
            int(row["run_no"]),
            str(row["run_id"]),
            Path(str(row["config_path"])),
            Path(str(row["run_dir"])),
            Path(str(row["db_path"])),
        )

    def run_sweeprun(self, sweep_id: int, run_no: int) -> dict[str, Any]:
        return self.run_one(self.sweeprun_spec(sweep_id, run_no))

    def run_generated(self, generated: list[GeneratedSweeprun], workers: int) -> list[dict[str, Any]]:
        specs = [row.spec for row in generated]
        if workers == 1:
            return [self.run_one(spec) for spec in specs]
        results: list[dict[str, Any]] = []
        for spec in specs:
            self.update_sweeprun(spec, status="running", started_at=utc_now(), error_text=None)
        with ProcessPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(run_sweeprun_worker, spec): spec for spec in specs}
            for future in as_completed(futures):
                result = future.result()
                spec = futures[future]
                self.update_sweeprun(spec, status=str(result["status"]), ended_at=utc_now(), result_json=json_compact(result), error_text=result.get("error_text"))
                results.append(result)
        return sorted(results, key=lambda row: int(row["run_no"]))

    def run_one(self, spec: SweeprunSpec) -> dict[str, Any]:
        self.update_sweeprun(spec, status="running", started_at=utc_now(), error_text=None)
        result = run_sweeprun_worker(spec)
        self.update_sweeprun(spec, status=str(result["status"]), ended_at=utc_now(), result_json=json_compact(result), error_text=result.get("error_text"))
        return result

    def config_path(self, sweep_id: int) -> Path:
        self.sweep_config_root.mkdir(parents=True, exist_ok=True)
        self.sweeprun_root.mkdir(parents=True, exist_ok=True)
        return self.sweep_config_root / f"s{sweep_id}.config.toml"

    def cleanup_sweep(self, sweep_id: int) -> int:
        with closing(self.connect()) as con:
            con.execute("delete from sweeprun where sweep_id = ?", (sweep_id,))
            con.commit()
        self.sweeprun_root.mkdir(parents=True, exist_ok=True)
        removed = 0
        for path in self.sweeprun_root.glob(f"sr_{sweep_id}_*"):
            if path.is_dir():
                shutil.rmtree(path)
                removed += 1
        return removed

    def insert_sweepruns(self, rows: list[GeneratedSweeprun]) -> None:
        now = utc_now()
        with closing(self.connect()) as con:
            con.executemany(
                """
                insert into sweeprun (sweep_id, run_no, run_id, status, config_path, run_dir, db_path, created_at)
                values (?, ?, ?, 'generated', ?, ?, ?, ?)
                """,
                [
                    (
                        row.spec.sweep_id,
                        row.spec.run_no,
                        row.spec.run_id,
                        str(row.spec.config_path),
                        str(row.spec.run_dir),
                        str(row.spec.db_path),
                        now,
                    )
                    for row in rows
                ],
            )
            con.commit()

    def init_db(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.sweep_config_root.mkdir(parents=True, exist_ok=True)
        self.sweeprun_root.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as con:
            con.execute(CREATE_SWEEP_SQL)
            con.execute(CREATE_SWEEPRUN_SQL)
            con.commit()

    def connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.db_path)
        con.row_factory = sqlite3.Row
        return con

    def upsert_sweep(self, sweep_id: int, config_path: Path, doc: str, status: str, now: str) -> None:
        with closing(self.connect()) as con:
            con.execute(
                """
                insert into sweep (sweep_id, config_path, doc, status, created_at, updated_at, started_at)
                values (?, ?, ?, ?, ?, ?, ?)
                on conflict(sweep_id) do update set
                  config_path = excluded.config_path,
                  doc = excluded.doc,
                  status = excluded.status,
                  updated_at = excluded.updated_at,
                  started_at = excluded.started_at,
                  ended_at = null,
                  error_text = null
                """,
                (sweep_id, str(config_path), doc, status, now, now, now),
            )
            con.commit()

    def update_sweep(self, sweep_id: int, **values: Any) -> None:
        update_row(self.connect, "sweep", "sweep_id = ?", [sweep_id], values)

    def update_sweeprun(self, spec: SweeprunSpec, **values: Any) -> None:
        update_row(self.connect, "sweeprun", "sweep_id = ? and run_no = ?", [spec.sweep_id, spec.run_no], values)


def load_sweep_file(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"sweep config not found: {path}")
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    sweep = raw.get("sweep")
    if not isinstance(sweep, dict):
        raise RuntimeError("missing [sweep]")
    doc = sweep.get("doc")
    if not isinstance(doc, str) or not doc.strip():
        raise RuntimeError("missing sweep doc")
    return raw


def run_sweeprun_worker(spec: SweeprunSpec) -> dict[str, Any]:
    started = perf_counter()
    try:
        result = SweeprunRunner().run(spec)
    except Exception as exc:
        return {
            "sweep_id": spec.sweep_id,
            "run_no": spec.run_no,
            "run_id": spec.run_id,
            "status": "failed",
            "timing_seconds": round(perf_counter() - started, 6),
            "error_text": str(exc),
        }
    return {
        "sweep_id": spec.sweep_id,
        "run_no": spec.run_no,
        "run_id": spec.run_id,
        "status": "complete",
        "timing_seconds": round(perf_counter() - started, 6),
        "stats": result.get("stats", {}),
    }


def expand_sweep(sweep_id: int, raw: dict[str, Any], root: Path) -> list[GeneratedSweeprun]:
    base = {key: deepcopy(value) for key, value in raw.items() if key != "sweep"}
    sweep = raw["sweep"]
    ranges = date_ranges(base, sweep)
    parameters = parameter_values(sweep.get("parameters", {}))
    rows: list[GeneratedSweeprun] = []
    for run_no, (date_range, combo) in enumerate(product(ranges, product(*[values for _, values in parameters]) if parameters else [()]), start=1):
        config = deepcopy(base)
        config["general"]["start"] = date_range["start"]
        config["general"]["end"] = date_range["end"]
        for (path, _values), value in zip(parameters, combo, strict=True):
            set_path(config, path, value)
        validate_params(config)
        run_id = f"sr_{sweep_id}_{run_no}"
        run_dir = root / run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        config_path = run_dir / f"{run_id}.config.toml"
        config_path.write_text(toml_dumps(config), encoding="utf-8")
        rows.append(GeneratedSweeprun(SweeprunSpec(sweep_id, run_no, run_id, config_path, run_dir, run_dir / f"{run_id}.db"), config))
    return rows


def date_ranges(base: dict[str, Any], sweep: dict[str, Any]) -> list[dict[str, str]]:
    rows = sweep.get("date_ranges")
    if rows is None:
        general = base["general"]
        return [{"start": str(general["start"]), "end": str(general["end"])}]
    if not isinstance(rows, list) or not rows:
        raise RuntimeError("[[sweep.date_ranges]] must not be empty")
    output = []
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("start"), str) or not isinstance(row.get("end"), str):
            raise RuntimeError("each [[sweep.date_ranges]] row needs start and end")
        output.append({"start": row["start"], "end": row["end"]})
    return output


def parameter_values(row: Any, prefix: tuple[str, ...] = ()) -> list[tuple[tuple[str, ...], list[Any]]]:
    if row is None:
        return []
    if not isinstance(row, dict):
        raise RuntimeError("[sweep.parameters] must be a table")
    output: list[tuple[tuple[str, ...], list[Any]]] = []
    for key, value in row.items():
        path = (*prefix, key)
        if isinstance(value, dict) and {"start", "stop", "step"} <= set(value):
            output.append((path, range_values(value)))
        elif isinstance(value, dict):
            output.extend(parameter_values(value, path))
        elif isinstance(value, list):
            output.append((path, value))
        else:
            output.append((path, [value]))
    return output


def range_values(row: dict[str, Any]) -> list[int | float]:
    start = row["start"]
    stop = row["stop"]
    step = row["step"]
    if not isinstance(start, int | float) or not isinstance(stop, int | float) or not isinstance(step, int | float) or step == 0:
        raise RuntimeError("range parameters need numeric start, stop, and non-zero step")
    values = []
    current = start
    if step > 0:
        while current <= stop:
            values.append(current)
            current += step
    else:
        while current >= stop:
            values.append(current)
            current += step
    return values


def set_path(row: dict[str, Any], path: tuple[str, ...], value: Any) -> None:
    target = row
    for key in path[:-1]:
        child = target.get(key)
        if not isinstance(child, dict):
            raise RuntimeError(f"missing parameter path: {'.'.join(path)}")
        target = child
    if path[-1] not in target:
        raise RuntimeError(f"missing parameter path: {'.'.join(path)}")
    target[path[-1]] = value


def toml_dumps(row: dict[str, Any]) -> str:
    lines: list[str] = []
    write_table(lines, (), row)
    return "\n".join(lines).strip() + "\n"


def write_table(lines: list[str], prefix: tuple[str, ...], row: dict[str, Any]) -> None:
    scalars = [(key, value) for key, value in row.items() if not isinstance(value, dict | list)]
    tables = [(key, value) for key, value in row.items() if isinstance(value, dict)]
    arrays = [(key, value) for key, value in row.items() if isinstance(value, list)]
    if prefix:
        lines.append("")
        lines.append(f"[{'.'.join(prefix)}]")
    for key, value in scalars:
        lines.append(f"{key} = {toml_value(value)}")
    for key, values in arrays:
        if all(isinstance(item, dict) for item in values):
            for item in values:
                lines.append("")
                lines.append(f"[[{'.'.join((*prefix, key))}]]")
                write_table_body(lines, item)
        else:
            lines.append(f"{key} = {toml_value(values)}")
    for key, value in tables:
        write_table(lines, (*prefix, key), value)


def write_table_body(lines: list[str], row: dict[str, Any]) -> None:
    for key, value in row.items():
        if isinstance(value, dict):
            raise RuntimeError("nested array tables are not supported")
        lines.append(f"{key} = {toml_value(value)}")


def toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return json.dumps(value)
    if isinstance(value, int | float):
        return str(value)
    if isinstance(value, list):
        return "[" + ", ".join(toml_value(item) for item in value) + "]"
    raise RuntimeError(f"unsupported TOML value: {value!r}")


def update_row(connect: Any, table: str, where: str, where_values: list[Any], values: dict[str, Any]) -> None:
    if not values:
        return
    values = {**values, "updated_at": utc_now()} if table == "sweep" else values
    keys = list(values)
    sql = ", ".join(f"{key} = ?" for key in keys)
    with closing(connect()) as con:
        con.execute(f"update {table} set {sql} where {where}", [values[key] for key in keys] + where_values)
        con.commit()


def json_compact(row: Any) -> str:
    return json.dumps(row, sort_keys=True, separators=(",", ":"))


def utc_now() -> str:
    return datetime.now(UTC).isoformat()
