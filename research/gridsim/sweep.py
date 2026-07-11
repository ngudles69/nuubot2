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
import sys
from time import perf_counter
from typing import Any
import tomllib

from . import daterange
from .config import SWEEP_CONFIG_ROOT, SWEEP_DB_PATH, SWEEPRUN_ROOT, validate_params
from .executor_registry import executor_family
from .executor_validation import validate_executor_params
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
  date_range_name text,
  date_range_start text,
  date_range_end text,
  result_json text not null default '{}',
  error_text text,
  created_at text not null,
  started_at text,
  ended_at text,
  primary key (sweep_id, run_no)
)
"""

CREATE_DATE_RANGE_SQL = """
create table if not exists date_range (
  date_range_name text primary key,
  start text not null,
  end text not null,
  description text not null default '',
  source text not null default 'registry'
)
"""

SWEEPRUN_EXTRA_COLUMNS = {
    "date_range_name": "text",
    "date_range_start": "text",
    "date_range_end": "text",
}

CONFIG_RESULT_COLUMNS: tuple[tuple[str, str], ...] = (
    ("date_range_name", "text"),
    ("date_range_start", "text"),
    ("date_range_end", "text"),
    ("symbol", "text"),
    ("start", "text"),
    ("end", "text"),
    ("opp_executor", "integer"),
    ("signal_kind", "text"),
    ("executor_kind", "text"),
    ("risk_kind", "text"),
    ("signaler_name", "text"),
    ("executor_param_name", "text"),
    ("run_name", "text"),
    ("combo_name", "text"),
    ("executor_side", "text"),
    ("entry_price", "real"),
    ("investment", "real"),
    ("risk_pct", "real"),
    ("atr_multiple", "real"),
    ("reward_r_multiple", "real"),
    ("stop_r_multiple", "real"),
    ("trail_stop", "integer"),
    ("trail_r_multiple", "real"),
    ("min_notional", "real"),
    ("sigdir_atr_multiple", "real"),
    ("oppdir_atr_multiple", "real"),
    ("signaler_config_json", "text"),
    ("executor_config_json", "text"),
    ("risk_config_json", "text"),
)

STAT_RESULT_COLUMNS: tuple[tuple[str, str, str], ...] = (
    ("bot", "text", "bot"),
    ("duration_seconds", "real", "duration_seconds"),
    ("active_duration_seconds", "real", "active_duration_seconds"),
    ("apr_basis", "text", "apr_basis"),
    ("botruns", "integer", "botruns"),
    ("positions", "integer", "positions"),
    ("closed_positions", "integer", "closed_positions"),
    ("orders", "integer", "orders"),
    ("fills", "integer", "fills"),
    ("canceled_orders", "integer", "canceled_orders"),
    ("wins", "integer", "wins"),
    ("losses", "integer", "losses"),
    ("flats", "integer", "flats"),
    ("win_pct", "real", "win_pct"),
    ("loss_pct", "real", "loss_pct"),
    ("net_profit", "real", "net_pnl"),
    ("net_pnl", "real", "net_pnl"),
    ("net_profit_pct", "real", "net_profit_pct"),
    ("apr_pct", "real", "apr_pct"),
    ("gross_profit", "real", "gross_profit"),
    ("gross_loss", "real", "gross_loss"),
    ("expected_value", "real", "expected_value"),
    ("profit_factor", "real", "profit_factor"),
    ("payoff_ratio", "real", "payoff_ratio"),
    ("sharpe_ratio", "real", "sharpe_ratio"),
    ("average_win_size", "real", "average_win_size"),
    ("largest_win_size", "real", "largest_win_size"),
    ("smallest_win_size", "real", "smallest_win_size"),
    ("longest_win_streak", "integer", "longest_win_streak"),
    ("average_loss_size", "real", "average_loss_size"),
    ("largest_loss_size", "real", "largest_loss_size"),
    ("smallest_loss_size", "real", "smallest_loss_size"),
    ("longest_loss_streak", "integer", "longest_loss_streak"),
    ("max_dd_source", "text", "max_drawdown_source"),
    ("max_dd", "real", "max_drawdown"),
    ("max_dd_pct", "real", "max_drawdown_pct"),
    ("total_dd", "real", "total_drawdown"),
    ("average_dd", "real", "average_drawdown"),
    ("longest_dd", "integer", "longest_drawdown"),
    ("recovery_factor", "real", "recovery_factor"),
    ("botrun_max_dd", "real", "botrun_max_drawdown"),
    ("botrun_max_dd_pct", "real", "botrun_max_drawdown_pct"),
    ("fees", "real", "fees"),
    ("ending_equity", "real", "ending_equity"),
    ("long_botruns", "integer", "long_botruns"),
    ("long_win_pct", "real", "long_win_pct"),
    ("long_net_pnl", "real", "long_net_pnl"),
    ("long_average_profit", "real", "long_average_profit"),
    ("long_max_dd", "real", "long_max_dd"),
    ("long_profit_factor", "real", "long_profit_factor"),
    ("long_sharpe_ratio", "real", "long_sharpe_ratio"),
    ("short_botruns", "integer", "short_botruns"),
    ("short_win_pct", "real", "short_win_pct"),
    ("short_net_pnl", "real", "short_net_pnl"),
    ("short_average_profit", "real", "short_average_profit"),
    ("short_max_dd", "real", "short_max_dd"),
    ("short_profit_factor", "real", "short_profit_factor"),
    ("short_sharpe_ratio", "real", "short_sharpe_ratio"),
)


def result_column_defs() -> str:
    columns = [f"{name} {kind}" for name, kind in CONFIG_RESULT_COLUMNS]
    columns.extend(f"{name} {kind}" for name, kind, _source in STAT_RESULT_COLUMNS)
    return ",\n  ".join(columns)


def result_columns_dict() -> dict[str, str]:
    columns = {name: kind for name, kind in CONFIG_RESULT_COLUMNS}
    columns.update({name: kind for name, kind, _source in STAT_RESULT_COLUMNS})
    columns["timing_seconds"] = "real"
    return columns


RESULT_COLUMN_NAMES = [name for name, _kind in CONFIG_RESULT_COLUMNS] + [name for name, _kind, _source in STAT_RESULT_COLUMNS] + ["timing_seconds"]

CREATE_SWEEPRUN_RESULT_SQL = f"""
create table if not exists sweeprun_result (
  sweep_id integer not null,
  run_no integer not null,
  run_id text not null,
  {result_column_defs()},
  timing_seconds real,
  primary key (sweep_id, run_no)
)
"""

CREATE_SWEEPRUN_EXECUTOR_RESULT_SQL = f"""
create table if not exists sweeprun_executor_result (
  sweep_id integer not null,
  run_no integer not null,
  run_id text not null,
  executor_index integer not null,
  executor_name text,
  executor_title text,
  {result_column_defs()},
  timing_seconds real,
  primary key (sweep_id, run_no, executor_index)
)
"""

CREATE_SWEEPRUN_SUMMARY_VIEW_SQL = f"""
create view sweeprun_summary as
select
  r.sweep_id,
  r.run_no,
  r.run_id,
  r.status,
  r.config_path,
  r.run_dir,
  r.db_path,
  r.started_at,
  r.ended_at,
  r.error_text,
  s.{", s.".join(RESULT_COLUMN_NAMES)}
from sweeprun r
left join sweeprun_result s
  on s.sweep_id = r.sweep_id
 and s.run_no = r.run_no
"""

CREATE_SWEEPRUN_EXECUTOR_SUMMARY_VIEW_SQL = f"""
create view sweeprun_executor_summary as
select
  r.sweep_id,
  r.run_no,
  r.run_id,
  r.run_id as sweeprun_id,
  r.status,
  r.config_path,
  r.run_dir,
  r.db_path,
  r.started_at,
  r.ended_at,
  r.error_text,
  e.executor_index,
  e.executor_index as executor_id,
  e.executor_name,
  e.executor_title,
  e.date_range_name as datename,
  e.{", e.".join(RESULT_COLUMN_NAMES)}
from sweeprun r
join sweeprun_executor_result e
  on e.sweep_id = r.sweep_id
and e.run_no = r.run_no
"""

CREATE_SWEEP_EXECUTOR_STANDARD_RESULT_VIEW_SQL = """
create view sweep_executor_standard_result as
with base as (
  select
    e.sweep_id,
    e.run_no,
    e.run_id,
    e.executor_index,
    e.executor_kind,
    e.executor_param_name,
    e.signal_kind,
    e.signaler_name,
    e.symbol,
    e.run_name,
    e.date_range_name,
    e.date_range_start,
    e.date_range_end,
    e.duration_seconds,
    e.timing_seconds,
    e.botruns,
    e.wins,
    e.losses,
    e.win_pct,
    e.net_profit,
    e.gross_profit,
    e.gross_loss,
    e.fees,
    e.net_profit_pct,
    e.apr_pct,
    e.max_dd,
    e.max_dd_pct,
    r.started_at,
    r.ended_at
  from sweeprun_executor_result e
  join sweeprun r
    on r.sweep_id = e.sweep_id
   and r.run_no = e.run_no
)
select
  'period' as row_type,
  1 as row_order,
  run_no as period_order,
  sweep_id,
  run_no,
  run_id,
  executor_index,
  executor_kind,
  executor_param_name,
  signal_kind,
  signaler_name,
  symbol,
  run_name,
  date_range_name as period,
  timing_seconds as timing_s,
  botruns,
  wins,
  losses,
  win_pct as win_rate_pct,
  net_profit,
  gross_profit,
  gross_loss,
  fees,
  net_profit_pct,
  apr_pct,
  max_dd,
  max_dd_pct
from base
union all
select
  'rollup' as row_type,
  2 as row_order,
  999999 as period_order,
  sweep_id,
  null as run_no,
  null as run_id,
  executor_index,
  executor_kind,
  executor_param_name,
  signal_kind,
  signaler_name,
  symbol,
  run_name,
  min(date_range_name) || '-' || max(date_range_name) as period,
  (julianday(max(ended_at)) - julianday(min(started_at))) * 86400.0 as timing_s,
  sum(botruns) as botruns,
  sum(wins) as wins,
  sum(losses) as losses,
  100.0 * sum(wins) / nullif(sum(botruns), 0) as win_rate_pct,
  sum(net_profit) as net_profit,
  sum(gross_profit) as gross_profit,
  sum(gross_loss) as gross_loss,
  sum(fees) as fees,
  sum(net_profit_pct) as net_profit_pct,
  sum(net_profit_pct) * 31536000.0 / nullif(sum(duration_seconds), 0) as apr_pct,
  max(max_dd) as max_dd,
  max(max_dd_pct) as max_dd_pct
from base
group by
  sweep_id,
  executor_index,
  executor_kind,
  executor_param_name,
  signal_kind,
  signaler_name,
  symbol,
  run_name
"""


@dataclass(frozen=True, slots=True)
class GeneratedSweeprun:
    spec: SweeprunSpec
    config: dict[str, Any]
    date_range: daterange.DateRange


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

    def summary(self, sweep_id: int | None = None, executor: int | None = None, sort_by: str = "net_pnl", limit: int | None = None) -> list[dict[str, Any]]:
        self.init_db()
        table = "sweeprun_summary" if executor is None else "sweeprun_executor_summary"
        where_clauses = []
        params: list[Any] = []
        if sweep_id is not None:
            where_clauses.append("sweep_id = ?")
            params.append(sweep_id)
        if executor is not None:
            where_clauses.append("executor_index = ?")
            params.append(executor)
        where = f"where {' and '.join(where_clauses)}" if where_clauses else ""
        with closing(self.connect()) as con:
            rows = [
                dict(row)
                for row in con.execute(
                    f"""
                    select *
                    from {table}
                    {where}
                    order by sweep_id, run_no
                    """,
                    params,
                )
            ]
        metric_scope = "combined" if executor is None else f"Executor {executor}"
        output = [{**row, "metric_scope": row.get("executor_title") or metric_scope} for row in rows]
        output.sort(key=lambda row: summary_sort_value(row, sort_by), reverse=True)
        if limit is not None:
            output = output[: max(0, int(limit))]
        return output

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
        progress = SweepProgress(len(specs))
        progress.update(0)
        if workers == 1:
            results = []
            for spec in specs:
                result = self.run_one(spec)
                results.append(result)
                progress.update(len(results), f"{spec.run_id} {result['status']}")
            return results
        results: list[dict[str, Any]] = []
        for spec in specs:
            self.update_sweeprun(spec, status="running", started_at=utc_now(), error_text=None)
        with ProcessPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(run_sweeprun_worker, spec): spec for spec in specs}
            for future in as_completed(futures):
                result = future.result()
                spec = futures[future]
                self.finish_sweeprun(spec, result)
                results.append(result)
                progress.update(len(results), f"{spec.run_id} {result['status']}")
        return sorted(results, key=lambda row: int(row["run_no"]))

    def run_one(self, spec: SweeprunSpec) -> dict[str, Any]:
        self.update_sweeprun(spec, status="running", started_at=utc_now(), error_text=None)
        result = run_sweeprun_worker(spec)
        self.finish_sweeprun(spec, result)
        return result

    def finish_sweeprun(self, spec: SweeprunSpec, result: dict[str, Any]) -> None:
        with closing(self.connect()) as con:
            con.execute(
                """
                update sweeprun
                set status = ?, ended_at = ?, result_json = ?, error_text = ?
                where sweep_id = ? and run_no = ?
                """,
                (
                    str(result["status"]),
                    utc_now(),
                    json_compact(result),
                    result.get("error_text"),
                    spec.sweep_id,
                    spec.run_no,
                ),
            )
            delete_sweeprun_results(con, spec.sweep_id, spec.run_no)
            if result.get("status") == "complete":
                insert_sweeprun_results(con, spec, result)
            con.commit()

    def config_path(self, sweep_id: int) -> Path:
        self.sweep_config_root.mkdir(parents=True, exist_ok=True)
        self.sweeprun_root.mkdir(parents=True, exist_ok=True)
        return self.sweep_config_root / f"s{sweep_id}.config.toml"

    def cleanup_sweep(self, sweep_id: int) -> int:
        with closing(self.connect()) as con:
            con.execute("delete from sweeprun_executor_result where sweep_id = ?", (sweep_id,))
            con.execute("delete from sweeprun_result where sweep_id = ?", (sweep_id,))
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
            upsert_date_ranges(con, [row.date_range for row in rows])
            con.executemany(
                """
                insert into sweeprun (
                  sweep_id, run_no, run_id, status, config_path, run_dir, db_path,
                  date_range_name, date_range_start, date_range_end, created_at
                )
                values (?, ?, ?, 'generated', ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        row.spec.sweep_id,
                        row.spec.run_no,
                        row.spec.run_id,
                        str(row.spec.config_path),
                        str(row.spec.run_dir),
                        str(row.spec.db_path),
                        row.date_range.name,
                        row.date_range.start,
                        row.date_range.end,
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
            ensure_columns(con, "sweeprun", SWEEPRUN_EXTRA_COLUMNS)
            con.execute(CREATE_DATE_RANGE_SQL)
            con.execute(CREATE_SWEEPRUN_RESULT_SQL)
            con.execute(CREATE_SWEEPRUN_EXECUTOR_RESULT_SQL)
            ensure_columns(con, "sweeprun_result", result_columns_dict())
            ensure_columns(con, "sweeprun_executor_result", {"executor_name": "text", "executor_title": "text", **result_columns_dict()})
            backfill_window_apr(con, "sweeprun_result")
            backfill_window_apr(con, "sweeprun_executor_result")
            backfill_config_dimensions(con, "sweeprun_result")
            backfill_config_dimensions(con, "sweeprun_executor_result")
            refresh_date_ranges(con)
            con.execute("drop view if exists sweeprun_summary")
            con.execute("drop view if exists sweeprun_executor_summary")
            con.execute("drop view if exists sweep_executor_standard_result")
            con.execute(CREATE_SWEEPRUN_SUMMARY_VIEW_SQL)
            con.execute(CREATE_SWEEPRUN_EXECUTOR_SUMMARY_VIEW_SQL)
            con.execute(CREATE_SWEEP_EXECUTOR_STANDARD_RESULT_VIEW_SQL)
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


class SweepProgress:
    def __init__(self, total: int, width: int = 30) -> None:
        self.total = max(0, total)
        self.width = max(10, width)
        self.enabled = bool(self.total) and sys.stderr.isatty()
        self._last_len = 0

    def update(self, completed: int, label: str = "") -> None:
        if not self.enabled:
            return
        completed = max(0, min(completed, self.total))
        filled = int(self.width * completed / self.total) if self.total else self.width
        bar = "#" * filled + "-" * (self.width - filled)
        text = f"[{bar}] {completed}/{self.total}"
        if label:
            text = f"{text} {label}"
        padding = " " * max(0, self._last_len - len(text))
        end = "\n" if completed >= self.total else ""
        print(f"\r{text}{padding}", end=end, file=sys.stderr, flush=True)
        self._last_len = len(text)


def ensure_columns(con: sqlite3.Connection, table: str, columns: dict[str, str]) -> None:
    existing = {str(row["name"]) for row in con.execute(f"pragma table_info({table})")}
    for name, kind in columns.items():
        if name not in existing:
            con.execute(f"alter table {table} add column {name} {kind}")


def backfill_window_apr(con: sqlite3.Connection, table: str) -> None:
    end_expr = """
    case
      when length("end") = 10 and substr("end", 5, 1) = '-' and substr("end", 8, 1) = '-'
      then datetime("end", '+1 day')
      else "end"
    end
    """
    days_expr = f"(julianday({end_expr}) - julianday(start))"
    seconds_expr = f"({days_expr} * 86400.0)"
    con.execute(
        f"""
        update {table}
        set active_duration_seconds = duration_seconds
        where active_duration_seconds is null
          and duration_seconds is not null
        """
    )
    con.execute(
        f"""
        update {table}
        set duration_seconds = round({seconds_expr}, 3),
            apr_basis = 'window',
            apr_pct = case
              when net_profit_pct is null then null
              else round(net_profit_pct * 31536000.0 / {seconds_expr}, 8)
            end
        where start is not null
          and "end" is not null
          and coalesce(apr_basis, '') <> 'window'
          and {days_expr} > 0
        """
    )


def backfill_config_dimensions(con: sqlite3.Connection, table: str) -> None:
    key_columns = ["sweep_id", "run_no"]
    if table == "sweeprun_executor_result":
        key_columns.append("executor_index")
    rows = con.execute(
        f"""
        select {", ".join(key_columns)},
               symbol, start, "end", opp_executor, signal_kind, executor_kind, risk_kind,
               signaler_config_json, executor_config_json, risk_config_json
        from {table}
        """
    ).fetchall()
    update_columns = [
        "signaler_name",
        "executor_param_name",
        "run_name",
        "combo_name",
        "executor_side",
        "entry_price",
        "investment",
        "risk_pct",
        "atr_multiple",
        "reward_r_multiple",
        "stop_r_multiple",
        "trail_stop",
        "trail_r_multiple",
        "min_notional",
        "sigdir_atr_multiple",
        "oppdir_atr_multiple",
    ]
    for row in rows:
        config = {
            "symbol": row["symbol"],
            "start": row["start"],
            "end": row["end"],
            "opp_executor": bool(row["opp_executor"]),
            "signal_kind": row["signal_kind"],
            "executor_kind": row["executor_kind"],
            "risk_kind": row["risk_kind"],
            "signaler_config": parse_json_object(row["signaler_config_json"]),
            "executor_config": parse_json_object(row["executor_config_json"]),
            "risk_config": parse_json_object(row["risk_config_json"]),
        }
        dimensions = result_config_dimensions(config)
        con.execute(
            f"""
            update {table}
            set {", ".join(f"{column} = ?" for column in update_columns)}
            where {" and ".join(f"{column} = ?" for column in key_columns)}
            """,
            [dimensions.get(column) for column in update_columns] + [row[column] for column in key_columns],
        )


def refresh_date_ranges(con: sqlite3.Connection) -> None:
    upsert_date_ranges(con, daterange.ranges())


def upsert_date_ranges(con: sqlite3.Connection, rows: list[daterange.DateRange] | tuple[daterange.DateRange, ...]) -> None:
    con.executemany(
        """
        insert into date_range (date_range_name, start, end, description, source)
        values (?, ?, ?, ?, ?)
        on conflict(date_range_name) do update set
          start = excluded.start,
          end = excluded.end,
          description = excluded.description,
          source = excluded.source
        """,
        [(row.name, row.start, row.end, row.description, row.source) for row in rows],
    )


def delete_sweeprun_results(con: sqlite3.Connection, sweep_id: int, run_no: int) -> None:
    con.execute("delete from sweeprun_executor_result where sweep_id = ? and run_no = ?", (sweep_id, run_no))
    con.execute("delete from sweeprun_result where sweep_id = ? and run_no = ?", (sweep_id, run_no))


def insert_sweeprun_results(con: sqlite3.Connection, spec: SweeprunSpec, result: dict[str, Any]) -> None:
    row = con.execute(
        "select date_range_name, date_range_start, date_range_end from sweeprun where sweep_id = ? and run_no = ?",
        (spec.sweep_id, spec.run_no),
    ).fetchone()
    config = result.get("config") if isinstance(result.get("config"), dict) else sweep_config_summary(spec.config_path)
    config_row = result_config_row(config, row)
    stats = result.get("stats") if isinstance(result.get("stats"), dict) else {}
    timing = result.get("timing_seconds")
    combined = {
        "sweep_id": spec.sweep_id,
        "run_no": spec.run_no,
        "run_id": spec.run_id,
        **config_row,
        **stats_row_for_insert(stats),
        "timing_seconds": timing if isinstance(timing, int | float) else None,
    }
    insert_row(con, "sweeprun_result", combined)
    executors = result.get("executors")
    if not isinstance(executors, list):
        return
    for index, executor in enumerate(executors, start=1):
        if not isinstance(executor, dict):
            continue
        executor_stats = executor.get("stats") if isinstance(executor.get("stats"), dict) else {}
        executor_row = {
            "sweep_id": spec.sweep_id,
            "run_no": spec.run_no,
            "run_id": spec.run_id,
            "executor_index": executor.get("index") if isinstance(executor.get("index"), int) else index,
            "executor_name": executor.get("name"),
            "executor_title": executor.get("title") or f"Executor {index}",
            **config_row,
            **stats_row_for_insert(executor_stats),
            "timing_seconds": timing if isinstance(timing, int | float) else None,
        }
        insert_row(con, "sweeprun_executor_result", executor_row)


def insert_row(con: sqlite3.Connection, table: str, row: dict[str, Any]) -> None:
    keys = list(row)
    placeholders = ", ".join("?" for _key in keys)
    con.execute(
        f"insert into {table} ({', '.join(keys)}) values ({placeholders})",
        [row[key] for key in keys],
    )


def result_config_row(config: dict[str, Any], sweeprun_row: sqlite3.Row | None) -> dict[str, Any]:
    date_range_name = sweeprun_row["date_range_name"] if sweeprun_row is not None else config.get("date_range_name")
    date_range_start = sweeprun_row["date_range_start"] if sweeprun_row is not None else config.get("start")
    date_range_end = sweeprun_row["date_range_end"] if sweeprun_row is not None else config.get("end")
    dimensions = result_config_dimensions(config)
    return {
        "date_range_name": date_range_name,
        "date_range_start": date_range_start,
        "date_range_end": date_range_end,
        "symbol": config.get("symbol"),
        "start": config.get("start"),
        "end": config.get("end"),
        "opp_executor": 1 if config.get("opp_executor") else 0,
        "signal_kind": config.get("signal_kind"),
        "executor_kind": config.get("executor_kind"),
        "risk_kind": config.get("risk_kind"),
        **dimensions,
        "signaler_config_json": json_config(config.get("signaler_config")),
        "executor_config_json": json_config(config.get("executor_config")),
        "risk_config_json": json_config(config.get("risk_config")),
    }


def result_config_dimensions(config: dict[str, Any]) -> dict[str, Any]:
    signaler_config = config.get("signaler_config") if isinstance(config.get("signaler_config"), dict) else {}
    executor_config = config.get("executor_config") if isinstance(config.get("executor_config"), dict) else {}
    executor_kind = str(config.get("executor_kind") or executor_config.get("executor_kind") or "")
    executor_params = executor_params_for_kind(executor_kind, executor_config)
    signaler_name = signaler_display_name(signaler_config)
    executor_param_name = executor_display_name(executor_kind, executor_params)
    run_name = run_display_name(executor_param_name, signaler_name)
    return {
        "signaler_name": signaler_name,
        "executor_param_name": executor_param_name,
        "run_name": run_name,
        "combo_name": run_name,
        "executor_side": text_value(executor_params.get("side")),
        "entry_price": number_value(executor_params.get("entry_price")),
        "investment": number_value(executor_params.get("investment")),
        "risk_pct": number_value(executor_params.get("risk_pct")),
        "atr_multiple": number_value(executor_params.get("atr_multiple")),
        "reward_r_multiple": number_value(executor_params.get("reward_r_multiple")),
        "stop_r_multiple": number_value(executor_params.get("stop_r_multiple")),
        "trail_stop": bool_int(executor_params.get("trail_stop")),
        "trail_r_multiple": number_value(executor_params.get("trail_r_multiple")),
        "min_notional": number_value(executor_params.get("min_notional")),
        "sigdir_atr_multiple": number_value(executor_params.get("sigdir_atr_multiple")),
        "oppdir_atr_multiple": number_value(executor_params.get("oppdir_atr_multiple")),
    }


def executor_params_for_kind(executor_kind: str, executor_config: dict[str, Any]) -> dict[str, Any]:
    family = executor_family(executor_kind)
    if family == "tradebot":
        params = executor_config.get("tradebot")
    elif family == "pbot":
        params = executor_config.get("pbot")
    elif family == "pyramidbot":
        params = executor_config.get("pyramidbot")
    elif family == "grid":
        params = executor_config.get("grid")
    else:
        params = None
    return params if isinstance(params, dict) else {}


def signaler_display_name(signaler_config: dict[str, Any]) -> str | None:
    signal_kind = str(signaler_config.get("signal_kind") or "")
    if signal_kind == "emacross":
        params = signaler_config.get("emacross") if isinstance(signaler_config.get("emacross"), dict) else {}
        fast = params.get("ema_fast")
        slow = params.get("ema_slow")
        regime = params.get("ema_regime")
        parts: list[str] = []
        if fast is not None and slow is not None:
            parts.append(f"EMA Cross {fmt_label_number(fast)}/{fmt_label_number(slow)}")
        else:
            parts.append("EMA Cross")
        if regime is not None:
            parts.append(f"Regime: EMA {fmt_label_number(regime)}")
        return " ".join(parts)
    return signal_kind or None


def executor_display_name(executor_kind: str, executor_params: dict[str, Any]) -> str | None:
    parts: list[str] = []
    atr = executor_params.get("atr_multiple")
    if atr is not None:
        parts.append(f"ATR {fmt_decimal_label(atr)}")
    if executor_kind == "trailing-tradebot":
        parts.append(f"TSL {fmt_label_number(executor_params.get('trail_r_multiple') or 1)}R")
    elif executor_kind in {"tradebot", "simtradebot"} and executor_params.get("reward_r_multiple") is not None:
        parts.append(f"RR 1:{fmt_label_number(executor_params.get('reward_r_multiple'))}")
    elif executor_family(executor_kind) == "pbot" and executor_params.get("trail_r_multiple") is not None:
        parts.append(f"Trail {fmt_label_number(executor_params.get('trail_r_multiple'))}R")
    elif executor_family(executor_kind) == "pyramidbot" and executor_params.get("trail_r_multiple") is not None:
        parts.append(f"Pyramid Trail {fmt_label_number(executor_params.get('trail_r_multiple'))}R")
    elif executor_family(executor_kind) == "grid":
        sigdir_atr = executor_params.get("sigdir_atr_multiple")
        oppdir_atr = executor_params.get("oppdir_atr_multiple")
        if sigdir_atr is not None and oppdir_atr is not None:
            parts.append(f"ATR Bounds {fmt_decimal_label(sigdir_atr)}/{fmt_decimal_label(oppdir_atr)}")
        else:
            parts.append("Grid")
    return " ".join(parts) if parts else (executor_kind or None)


def run_display_name(executor_name: str | None, signaler_name: str | None) -> str | None:
    parts = [part for part in (executor_name, signaler_name) if part]
    return " | ".join(parts) if parts else None


def number_value(value: Any) -> float | None:
    if isinstance(value, int | float):
        return float(value)
    return None


def text_value(value: Any) -> str | None:
    return str(value) if isinstance(value, str) and value else None


def bool_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return 1 if value else 0
    return None


def fmt_label_number(value: Any) -> str:
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else f"{value:g}"
    return str(value)


def fmt_decimal_label(value: Any) -> str:
    if isinstance(value, int):
        return f"{value:.1f}"
    if isinstance(value, float):
        return f"{value:.1f}" if value.is_integer() else f"{value:g}"
    return str(value)


def stats_row_for_insert(stats: dict[str, Any]) -> dict[str, Any]:
    return {column: stats.get(source) for column, _kind, source in STAT_RESULT_COLUMNS}


def json_config(value: Any) -> str:
    if isinstance(value, dict):
        return json_compact(value)
    return "{}"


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
        "config": sweep_config_summary(spec.config_path),
        "stats": result.get("stats", {}),
        "executors": compact_executor_results(result.get("executors", [])),
    }


def sweeprun_summary(row: dict[str, Any], executor: int | None) -> dict[str, Any]:
    result = parse_json_object(row.get("result_json"))
    config = result.get("config")
    if not isinstance(config, dict):
        config = sweep_config_summary(Path(str(row["config_path"])))
    stats, metric_scope = metric_stats(result, executor)
    output: dict[str, Any] = {
        "sweep_id": row["sweep_id"],
        "run_no": row["run_no"],
        "run_id": row["run_id"],
        "status": row["status"],
        "metric_scope": metric_scope,
        "config_path": row["config_path"],
        "run_dir": row["run_dir"],
        "started_at": row["started_at"],
        "ended_at": row["ended_at"],
        "error_text": row["error_text"],
    }
    output.update(config)
    for key in (
        "duration_seconds",
        "active_duration_seconds",
        "apr_basis",
        "botruns",
        "wins",
        "losses",
        "flats",
        "positions",
        "orders",
        "fills",
        "canceled_orders",
        "net_pnl",
        "net_profit_pct",
        "apr_pct",
        "gross_profit",
        "gross_loss",
        "expected_value",
        "profit_factor",
        "payoff_ratio",
        "max_drawdown_source",
        "max_drawdown",
        "max_drawdown_pct",
        "total_drawdown",
        "average_drawdown",
        "longest_drawdown",
        "botrun_max_drawdown",
        "botrun_max_drawdown_pct",
        "fees",
        "ending_equity",
    ):
        output[key] = stats.get(key)
    timing = result.get("timing_seconds")
    output["timing_seconds"] = timing if isinstance(timing, int | float) else None
    return output


def metric_stats(result: dict[str, Any], executor: int | None) -> tuple[dict[str, Any], str]:
    if executor is None:
        stats = result.get("stats")
        return stats if isinstance(stats, dict) else {}, "combined"
    executors = result.get("executors")
    if not isinstance(executors, list) or executor < 1 or executor > len(executors):
        return {}, f"executor_{executor}"
    row = executors[executor - 1]
    if not isinstance(row, dict):
        return {}, f"executor_{executor}"
    title = str(row.get("title") or f"Executor {executor}")
    stats = row.get("stats")
    return stats if isinstance(stats, dict) else {}, title


def compact_executor_results(rows: Any) -> list[dict[str, Any]]:
    if not isinstance(rows, list):
        return []
    output = []
    for index, row in enumerate(rows, start=1):
        if not isinstance(row, dict):
            continue
        output.append(
            {
                "index": index,
                "name": row.get("name"),
                "title": row.get("title") or f"Executor {index}",
                "stats": row.get("stats") if isinstance(row.get("stats"), dict) else {},
            }
        )
    return output


def sweep_config_summary(path: Path) -> dict[str, Any]:
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    general = raw.get("general") if isinstance(raw.get("general"), dict) else {}
    signaler = raw.get("signaler") if isinstance(raw.get("signaler"), dict) else {}
    executor = raw.get("executor") if isinstance(raw.get("executor"), dict) else {}
    risk = raw.get("risk") if isinstance(raw.get("risk"), dict) else {}
    signal_kind = str(signaler.get("signal_kind") or "")
    executor_kind = str(executor.get("executor_kind") or "")
    risk_kind = str(risk.get("risk_kind") or "")
    output: dict[str, Any] = {
        "symbol": general.get("symbol"),
        "start": general.get("start"),
        "end": general.get("end"),
        "opp_executor": bool(general.get("opp_executor", False)),
        "signal_kind": signal_kind or None,
        "executor_kind": executor_kind or None,
        "risk_kind": risk_kind or None,
        "signaler_config": signaler,
        "executor_config": executor,
        "risk_config": risk,
    }
    return output


def parse_json_object(value: Any) -> dict[str, Any]:
    if not isinstance(value, str) or not value.strip():
        return {}
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def summary_sort_value(row: dict[str, Any], key: str) -> tuple[int, float | str]:
    value = row.get(key)
    if isinstance(value, int | float):
        return (1, float(value))
    if value is None:
        return (0, "")
    return (1, str(value))


def expand_sweep(sweep_id: int, raw: dict[str, Any], root: Path) -> list[GeneratedSweeprun]:
    base = {key: deepcopy(value) for key, value in raw.items() if key != "sweep"}
    sweep = raw["sweep"]
    ranges = date_ranges(base, sweep)
    parameters = parameter_values(sweep.get("parameters", {}))
    rows: list[GeneratedSweeprun] = []
    for run_no, (date_range, combo) in enumerate(product(ranges, product(*[values for _, values in parameters]) if parameters else [()]), start=1):
        config = deepcopy(base)
        config["general"]["start"] = date_range.start
        config["general"]["end"] = date_range.end
        for (path, _values), value in zip(parameters, combo, strict=True):
            set_path(config, path, value)
        validate_params(config)
        validate_executor_params(config)
        run_id = f"sr_{sweep_id}_{run_no}"
        run_dir = root / run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        config_path = run_dir / f"{run_id}.config.toml"
        config_path.write_text(toml_dumps(config), encoding="utf-8")
        rows.append(GeneratedSweeprun(SweeprunSpec(sweep_id, run_no, run_id, config_path, run_dir, run_dir / f"{run_id}.db"), config, date_range))
    return rows


def date_ranges(base: dict[str, Any], sweep: dict[str, Any]) -> list[daterange.DateRange]:
    rows = sweep.get("date_ranges")
    if rows is None:
        general = base["general"]
        start = str(general["start"])
        end = str(general["end"])
        daterange.validate_date(start, end)
        return [daterange.DateRange(f"ADHOC-{start}-{end}", start, end, "Ad hoc range from [general]", "adhoc")]
    if not isinstance(rows, list) or not rows:
        raise RuntimeError("[[sweep.date_ranges]] must not be empty")
    output = []
    for row in rows:
        if not isinstance(row, dict):
            raise RuntimeError("[[sweep.date_ranges]] rows must be tables")
        name = row.get("name")
        start = row.get("start")
        end = row.get("end")
        if isinstance(name, str) and name.strip():
            resolved = daterange.resolve(name)
            output.append(resolved)
            continue
        if not isinstance(start, str) or not isinstance(end, str):
            raise RuntimeError("each [[sweep.date_ranges]] row needs name or start/end")
        daterange.validate_date(start, end)
        label = str(row.get("label") or row.get("date_range_name") or f"ADHOC-{start}-{end}")
        output.append(daterange.DateRange(daterange.normalize(label), start, end, "Ad hoc sweep range", "adhoc"))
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
