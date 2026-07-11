from __future__ import annotations

import argparse
from contextlib import closing
from datetime import UTC, datetime
import json
from pathlib import Path
import shutil
import sqlite3
from time import perf_counter
from typing import Any

from .config import DB_PATH, RESULT_ROOT, executor_investment, load_bot_config, resolve_template
from .report import lifecycle_botruns, write_result
from .runner_select import run_config
from .sweep import SweepManager


CREATE_BOT_SQL = """
create table if not exists bot (
  bot_id integer primary key autoincrement,
  name text not null,
  status text not null,
  template_path text not null,
  config_json text not null,
  result_json text not null default '{}',
  error_text text,
  created_at text not null,
  updated_at text not null,
  last_run_at text
)
"""

CREATE_LEDGER_SQL = """
create table if not exists ledgers (
  ledger_id integer primary key autoincrement,
  bot_id integer not null,
  run_dir text not null,
  realized_pnl real not null,
  fees real not null,
  created_at text not null
)
"""

CREATE_POSITIONS_SQL = """
create table if not exists positions (
  row_id integer primary key autoincrement,
  ledger_id integer not null,
  position_id text not null,
  side text not null,
  level integer not null,
  qty real not null,
  cash real not null,
  status text not null,
  opened_at integer,
  closed_at integer,
  realized_pnl real not null,
  trade_failure_reason text not null default ''
)
"""

CREATE_ORDERS_SQL = """
create table if not exists orders (
  row_id integer primary key autoincrement,
  ledger_id integer not null,
  order_id integer not null,
  position_id text not null,
  role text not null,
  side text not null,
  order_type text not null,
  level integer not null,
  qty real not null,
  price real not null,
  status text not null
)
"""

CREATE_FILLS_SQL = """
create table if not exists fills (
  row_id integer primary key autoincrement,
  ledger_id integer not null,
  fill_id integer not null,
  order_id integer not null,
  position_id text not null,
  side text not null,
  qty real not null,
  price real not null,
  fee real not null,
  liquidity text not null,
  ts integer not null
)
"""

CREATE_BOTRUNS_SQL = """
create table if not exists botruns (
  row_id integer primary key autoincrement,
  ledger_id integer not null,
  botrun_index integer not null,
  botrun_id text not null,
  side text not null,
  reason text not null,
  ts_start integer not null,
  ts_stop integer not null,
  duration_seconds real not null,
  investment real not null,
  pnl real not null,
  net_profit_pct real,
  apr_pct real,
  fees real not null,
  positions integer not null,
  orders integer not null,
  fills integer not null,
  analysis_status text not null default '',
  failure_category text not null default '',
  failure_subcategory text not null default '',
  failure_reason text not null default '',
  failure_description text not null default '',
  wrong_assumption text not null default '',
  failure_tags_json text not null default '[]',
  what_could_be_done text not null default '',
  suggested_action text not null default '',
  review_confidence real,
  reviewed_at text,
  reviewed_by text
)
"""


class BotManager:
    def __init__(self, db_path: Path = DB_PATH, result_root: Path = RESULT_ROOT) -> None:
        self.db_path = db_path
        self.result_root = result_root

    def create(self, config_file: str) -> int:
        self.init_db()
        path = resolve_template(config_file)
        config = load_bot_config(path)
        now = utc_now()
        with closing(self.connect()) as con:
            cur = con.execute(
                """
                insert into bot (name, status, template_path, config_json, created_at, updated_at)
                values (?, 'configured', ?, ?, ?, ?)
                """,
                (config.name, str(path), json.dumps(config.raw, sort_keys=True, separators=(",", ":")), now, now),
            )
            bot_id = int(cur.lastrowid)
            run_dir = self.result_root / run_dir_name(bot_id)
            active_config = run_dir / "config.toml"
            run_dir.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, active_config)
            con.execute("update bot set template_path = ? where bot_id = ?", (str(active_config), bot_id))
            con.commit()
            return bot_id

    def run(self, bot_id: int, argv: list[str]) -> dict[str, Any]:
        self.init_db()
        row = self.get_row(bot_id)
        template_path = Path(str(row["template_path"]))
        now = utc_now()
        self.update(bot_id, status="running", error_text=None, last_run_at=now, updated_at=now)
        started = perf_counter()
        try:
            config = load_bot_config(template_path)
            self.update(bot_id, config_json=json.dumps(config.raw, sort_keys=True, separators=(",", ":")))
            output = run_config(config)
            run_dir = self.result_root / run_dir_name(bot_id)
            result = write_result(run_dir, template_path, output, ["./gridsim.sh", *argv], perf_counter() - started)
            self.store_ledger(bot_id, str(run_dir), output)
            db_file = f"{run_dir.name}.db"
            shutil.copyfile(self.db_path, run_dir / db_file)
        except Exception as exc:
            self.update(bot_id, status="error", error_text=str(exc), updated_at=utc_now())
            raise
        self.update(bot_id, status="complete", result_json=json.dumps(result, sort_keys=True, separators=(",", ":")), updated_at=utc_now())
        return {"bot_id": bot_id, **result}

    def get(self, bot_id: int) -> dict[str, Any]:
        row = self.get_row(bot_id)
        return dict(row)

    def list(self) -> list[dict[str, Any]]:
        self.init_db()
        with closing(self.connect()) as con:
            return [dict(row) for row in con.execute("select bot_id, name, status, template_path, last_run_at from bot order by bot_id")]

    def init_db(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as con:
            con.execute(CREATE_BOT_SQL)
            con.execute(CREATE_LEDGER_SQL)
            con.execute(CREATE_POSITIONS_SQL)
            con.execute(CREATE_ORDERS_SQL)
            con.execute(CREATE_FILLS_SQL)
            con.execute(CREATE_BOTRUNS_SQL)
            ensure_columns(con, "positions", {"trade_failure_reason": "text not null default ''"})
            ensure_columns(
                con,
                "botruns",
                {
                    "analysis_status": "text not null default ''",
                    "failure_category": "text not null default ''",
                    "failure_subcategory": "text not null default ''",
                    "failure_reason": "text not null default ''",
                    "failure_description": "text not null default ''",
                    "wrong_assumption": "text not null default ''",
                    "failure_tags_json": "text not null default '[]'",
                    "what_could_be_done": "text not null default ''",
                    "suggested_action": "text not null default ''",
                    "review_confidence": "real",
                    "reviewed_at": "text",
                    "reviewed_by": "text",
                },
            )
            con.commit()

    def connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.db_path)
        con.row_factory = sqlite3.Row
        return con

    def get_row(self, bot_id: int) -> sqlite3.Row:
        self.init_db()
        with closing(self.connect()) as con:
            row = con.execute("select * from bot where bot_id = ?", (bot_id,)).fetchone()
        if row is None:
            raise RuntimeError(f"bot not found: {bot_id}")
        return row

    def update(self, bot_id: int, **values: Any) -> None:
        if not values:
            return
        keys = list(values)
        sql = ", ".join(f"{key} = ?" for key in keys)
        with closing(self.connect()) as con:
            con.execute(f"update bot set {sql} where bot_id = ?", [values[key] for key in keys] + [bot_id])
            con.commit()

    def store_ledger(self, bot_id: int, run_dir: str, output: Any) -> int:
        now = utc_now()
        last_ledger_id = 0
        with closing(self.connect()) as con:
            for executor in output.executors():
                fees = sum(fill.fee for fill in executor.ledger.fills)
                cur = con.execute(
                    "insert into ledgers (bot_id, run_dir, realized_pnl, fees, created_at) values (?, ?, ?, ?, ?)",
                    (bot_id, run_dir, executor.ledger.realized_pnl(), fees, now),
                )
                ledger_id = int(cur.lastrowid)
                last_ledger_id = ledger_id
                con.executemany(
                    """
                    insert into positions (ledger_id, position_id, side, level, qty, cash, status, opened_at, closed_at, realized_pnl, trade_failure_reason)
                    values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            ledger_id,
                            position.position_id,
                            position.side,
                            position.level,
                            position.qty,
                            position.cash,
                            position.status,
                            position.opened_at,
                            position.closed_at,
                            position.realized_pnl,
                            position.trade_failure_reason,
                        )
                        for position in executor.ledger.positions.values()
                    ],
                )
                con.executemany(
                    """
                    insert into orders (ledger_id, order_id, position_id, role, side, order_type, level, qty, price, status)
                    values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            ledger_id,
                            order.order_id,
                            order.position_id,
                            order.role,
                            order.side,
                            order.order_type,
                            order.level,
                            order.qty,
                            order.price,
                            order.status,
                        )
                        for order in executor.ledger.orders
                    ],
                )
                con.executemany(
                    """
                    insert into fills (ledger_id, fill_id, order_id, position_id, side, qty, price, fee, liquidity, ts)
                    values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            ledger_id,
                            fill.fill_id,
                            fill.order_id,
                            fill.position_id,
                            fill.side,
                            fill.qty,
                            fill.price,
                            fill.fee,
                            fill.liquidity,
                            fill.ts,
                        )
                        for fill in executor.ledger.fills
                    ],
                )
                con.executemany(
                    """
                    insert into botruns (
                      ledger_id, botrun_index, botrun_id, side, reason, ts_start, ts_stop,
                      duration_seconds, investment, pnl, net_profit_pct, apr_pct, fees,
                      positions, orders, fills, failure_reason, what_could_be_done
                    )
                    values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', '')
                    """,
                    [
                        (
                            ledger_id,
                            index,
                            row["botrun_id"],
                            row["side"],
                            row["reason"],
                            row["ts_start"],
                            row["ts_stop"],
                            row["duration_seconds"],
                            row["investment"],
                            row["pnl"],
                            row["net_profit_pct"],
                            row["apr_pct"],
                            row["fees"],
                            row["positions"],
                            row["orders"],
                            row["fills"],
                        )
                        for index, row in enumerate(lifecycle_botruns(executor, executor_investment(output.config)), start=1)
                    ],
                )
            con.commit()
            return last_ledger_id


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


def run_dir_name(bot_id: int) -> str:
    return f"bot_{bot_id}"


def ensure_columns(con: sqlite3.Connection, table: str, columns: dict[str, str]) -> None:
    existing = {row["name"] for row in con.execute(f"pragma table_info({table})")}
    for name, kind in columns.items():
        if name not in existing:
            con.execute(f"alter table {table} add column {name} {kind}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="./gridsim.sh")
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("create")
    create.add_argument("file")
    run = sub.add_parser("run")
    run.add_argument("bot_id", type=int)
    get = sub.add_parser("get")
    get.add_argument("bot_id", type=int)
    sub.add_parser("list")
    sweep = sub.add_parser("sweep")
    sweep_sub = sweep.add_subparsers(dest="sweep_command", required=True)
    sweep_run = sweep_sub.add_parser("run")
    sweep_run.add_argument("sweep_id", type=int)
    sweep_run.add_argument("--workers", type=int, default=1)
    sweep_purge = sweep_sub.add_parser("purge")
    sweep_purge.add_argument("sweep_id", type=int)
    sweep_summary = sweep_sub.add_parser("summary")
    sweep_summary.add_argument("sweep_id", nargs="?", type=int)
    sweep_summary.add_argument("--executor", type=int)
    sweep_summary.add_argument("--sort", default="net_pnl")
    sweep_summary.add_argument("--limit", type=int)
    sweep_sub.add_parser("list")
    sweeprun = sub.add_parser("sweeprun")
    sweeprun_sub = sweeprun.add_subparsers(dest="sweeprun_command", required=True)
    sweeprun_run = sweeprun_sub.add_parser("run")
    sweeprun_run.add_argument("sweep_id", type=int)
    sweeprun_run.add_argument("run_no", type=int)
    args = parser.parse_args(argv)
    manager = BotManager()
    if args.command == "create":
        print(f"bot_id {manager.create(args.file)}")
    elif args.command == "run":
        print(json.dumps(manager.run(args.bot_id, argv or ["run", str(args.bot_id)]), indent=2))
    elif args.command == "get":
        print(json.dumps(manager.get(args.bot_id), indent=2, default=str))
    elif args.command == "list":
        print(json.dumps(manager.list(), indent=2, default=str))
    elif args.command == "sweep":
        sweeps = SweepManager()
        if args.sweep_command == "run":
            print(json.dumps(sweeps.run(args.sweep_id, args.workers), indent=2, default=str))
        elif args.sweep_command == "purge":
            print(json.dumps(sweeps.purge(args.sweep_id), indent=2, default=str))
        elif args.sweep_command == "summary":
            print(json.dumps(sweeps.summary(args.sweep_id, args.executor, args.sort, args.limit), indent=2, default=str))
        elif args.sweep_command == "list":
            print(json.dumps(sweeps.list(), indent=2, default=str))
    elif args.command == "sweeprun":
        sweeps = SweepManager()
        if args.sweeprun_command == "run":
            print(json.dumps(sweeps.run_sweeprun(args.sweep_id, args.run_no), indent=2, default=str))
