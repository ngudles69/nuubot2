"""Bot control-plane operations."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
import json
from datetime import UTC, datetime
from pathlib import Path
import tomllib
from typing import Any, Iterator

from sqlalchemy import DateTime, Integer, String, Text, create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column
from sqlalchemy.pool import NullPool

from nuubot.core.config import bot_display_name
from nuubot.proof import DEFAULT_CANDLE_COLOR, DEFAULT_CANDLE_STYLE, DATA_ROOT, QUOTE_ROOT, RESULT_ROOT, RunConfig, run_proof


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB = ROOT / "workspace" / "db" / "backtest.db"
DEFAULT_TEMPLATE_DIR = ROOT / "workspace" / "templates"
EXECUTOR_KINDS = {"trade", "dca", "grid", "gridhedge", "pyramid", "cascade"}


class Base(DeclarativeBase):
    pass


def utc_now() -> datetime:
    return datetime.now(UTC)


class BotRow(Base):
    __tablename__ = "bot"

    bot_id       : Mapped[int]      = mapped_column(Integer, primary_key=True, autoincrement=True)
    name         : Mapped[str]      = mapped_column(String(128), index=True)
    status       : Mapped[str]      = mapped_column(String(32), index=True, default="configured")
    template_path: Mapped[str]      = mapped_column(Text, default="")
    config_json  : Mapped[str]      = mapped_column(Text)
    result_json  : Mapped[str]      = mapped_column(Text, default="{}")
    error_text   : Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at   : Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at   : Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)
    last_run_at  : Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class BotManager:
    def __init__(self, db_path: Path = DEFAULT_DB, template_dir: Path = DEFAULT_TEMPLATE_DIR) -> None:
        self.db_path = db_path
        self.template_dir = template_dir

    def create(self, config_file: str | Path) -> int:
        self.init_db()
        path = self.resolve_template(config_file)
        config = load_bot_config(path)
        row = BotRow(
            name=config["general"]["name"],
            status="configured",
            template_path=str(path),
            config_json=json.dumps(config, sort_keys=True, separators=(",", ":")),
        )
        with self.session() as session:
            session.add(row)
            session.commit()
            return row.bot_id

    def run(self, bot_id: int) -> dict[str, Any]:
        self.init_db()
        with self.session() as session:
            row = session.get(BotRow, bot_id)
            if row is None:
                raise RuntimeError(f"bot not found: {bot_id}")
            config = json.loads(row.config_json)
            row.status = "running"
            row.error_text = None
            row.last_run_at = utc_now()
            session.commit()

        try:
            result = run_backtest(bot_id, config)
        except Exception as exc:
            with self.session() as session:
                row = session.get(BotRow, bot_id)
                if row is not None:
                    row.status = "error"
                    row.error_text = str(exc)
                    session.commit()
            raise

        with self.session() as session:
            row = session.get(BotRow, bot_id)
            if row is not None:
                row.status = "complete"
                row.result_json = json.dumps(result, sort_keys=True, separators=(",", ":"))
                session.commit()
        return result

    def get(self, bot_id: int) -> BotRow:
        self.init_db()
        with self.session() as session:
            row = session.get(BotRow, bot_id)
            if row is None:
                raise RuntimeError(f"bot not found: {bot_id}")
            return row

    @contextmanager
    def session(self) -> Iterator[Session]:
        engine = self.engine()
        try:
            with Session(engine, expire_on_commit=False) as session:
                yield session
        finally:
            engine.dispose()

    def init_db(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        engine = self.engine()
        try:
            Base.metadata.create_all(engine)
        finally:
            engine.dispose()

    def engine(self) -> Engine:
        return create_engine(
            f"sqlite:///{self.db_path.as_posix()}",
            future=True,
            poolclass=NullPool,
            connect_args={"timeout": 30},
        )

    def resolve_template(self, config_file: str | Path) -> Path:
        path = Path(config_file)
        if path.exists():
            return path.resolve()
        template_path = self.template_dir / path
        if template_path.exists():
            return template_path.resolve()
        raise FileNotFoundError(f"bot template not found: {config_file}")


def load_bot_config(path: Path) -> dict[str, Any]:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    general = section(data, "general")
    signaler = section(data, "signaler")
    risk = section(data, "risk")
    executor = section(data, "executor")
    backtest = section(data, "backtest")

    symbol = require_text(general, "symbol")
    timeframe = require_text(general, "timeframe")
    quotes = require_text(general, "quotes")
    signal_kind = require_text(signaler, "signal_kind")
    risk_kind = require_text(risk, "risk_kind")
    executor_kind = require_text(executor, "executor_kind")
    if executor_kind not in EXECUTOR_KINDS:
        raise RuntimeError(f"unsupported executor_kind: {executor_kind}")
    if signal_kind != "emacross":
        raise RuntimeError(f"unsupported signal_kind: {signal_kind}")
    if timeframe != "1h":
        raise RuntimeError(f"unsupported timeframe for proof runner: {timeframe}")
    if quotes not in {"1s", "10s", "1m"}:
        raise RuntimeError(f"unsupported quotes: {quotes}")
    require_text(backtest, "start")
    require_text(backtest, "end")
    if executor_kind == "grid":
        grid = section(executor, "grid")
        grid["investment"] = require_number(grid, "investment")
        grid["upper_pct"] = require_number(grid, "upper_pct")
        grid["lower_pct"] = require_number(grid, "lower_pct")
        grid["levels"] = require_int(grid, "levels")

    general["symbol"] = symbol
    general["timeframe"] = timeframe
    general["quotes"] = quotes
    general["name"] = bot_display_name(general.get("name"), risk_kind, signal_kind, executor_kind)
    return data


def run_backtest(bot_id: int, config: dict[str, Any]) -> dict[str, Any]:
    executor_kind = config["executor"]["executor_kind"]
    if executor_kind == "trade":
        proof_executors = ("trade",)
        executor_config = None
    elif executor_kind == "grid":
        proof_executors = ("grid",)
        executor_config = config["executor"]["grid"]
    else:
        raise RuntimeError(f"runner pending for executor_kind: {executor_kind}")

    run_config = RunConfig(
        symbol=config["general"]["symbol"],
        timeframe=config["general"]["timeframe"],
        start=config["backtest"]["start"],
        end=config["backtest"]["end"],
        data_root=DATA_ROOT,
        quote_root=QUOTE_ROOT,
        quotes=config["general"]["quotes"],
        result_root=RESULT_ROOT,
        candle_style=DEFAULT_CANDLE_STYLE,
        candle_color=DEFAULT_CANDLE_COLOR,
        run_id=f"bot_{bot_id}",
        executor_config=executor_config,
    )
    run_dir, timer = run_proof(run_config, proof_executors)
    return {
        "bot_id": bot_id,
        "name": config["general"]["name"],
        "executor_kind": executor_kind,
        "run_dir": str(run_dir),
        "timing_seconds": timer.values,
    }


def section(data: dict[str, Any], name: str) -> dict[str, Any]:
    value = data.get(name)
    if not isinstance(value, dict):
        raise RuntimeError(f"missing [{name}]")
    return value


def require_text(data: dict[str, Any], key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise RuntimeError(f"missing {key}")
    return value.strip()


def require_number(data: dict[str, Any], key: str) -> float:
    value = data.get(key)
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise RuntimeError(f"missing {key}")
    return float(value)


def require_int(data: dict[str, Any], key: str) -> int:
    value = data.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise RuntimeError(f"missing {key}")
    return value


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m nuubot.botmanager")
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("create")
    create.add_argument("-f", "--file", required=True)
    run = sub.add_parser("run")
    run.add_argument("bot_id", type=int)
    args = parser.parse_args(argv)

    manager = BotManager()
    if args.command == "create":
        print(f"bot_id {manager.create(args.file)}")
    elif args.command == "run":
        print(json.dumps(manager.run(args.bot_id), indent=2))


if __name__ == "__main__":
    main()
