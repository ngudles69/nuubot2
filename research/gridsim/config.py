from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
from typing import Any
import tomllib

from .account import Account


ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = Path(__file__).resolve().parents[3]
WORKSPACE = REPO_ROOT / "workspace"


def env_path(name: str, default: Path) -> Path:
    value = os.environ.get(name)
    return Path(value).resolve() if value else default


TEMPLATE_DIR = env_path("GRIDSIM_TEMPLATE_DIR", WORKSPACE / "research" / "gridsim" / "templates")
DB_PATH = env_path("GRIDSIM_DB_PATH", WORKSPACE / "research" / "gridsim" / "gridsim.db")
RESULT_ROOT = env_path("GRIDSIM_RESULT_ROOT", WORKSPACE / "research" / "gridsim")
SWEEP_CONFIG_ROOT = env_path("GRIDSIM_SWEEP_CONFIG_ROOT", WORKSPACE / "research" / "gridsim" / "sweeps")
SWEEPRUN_ROOT = env_path("GRIDSIM_SWEEPRUN_ROOT", WORKSPACE / "research" / "gridsim" / "sweepruns")
SWEEP_DB_PATH = env_path("GRIDSIM_SWEEP_DB_PATH", WORKSPACE / "research" / "gridsim" / "sweeps.db")

SIGNALER_KINDS = {"manual", "emacross"}
EXECUTOR_KINDS = {"grid", "pbot"}


@dataclass(frozen=True, slots=True)
class Event:
    kind: str
    ts: int
    bid: float = 0.0
    ask: float = 0.0
    side: str = ""
    signal_id: str = ""
    crossover_bar_ts: int = 0
    signal_bar_ts: int = 0


@dataclass(frozen=True, slots=True)
class GridConfig:
    side: str
    entry_price: float
    investment: float
    sigdir_pct: float
    oppdir_pct: float
    levels: int
    reserve_pct: float = 5.0


@dataclass(frozen=True, slots=True)
class PbotConfig:
    side: str
    entry_price: float
    investment: float
    risk_pct: float
    stop_loss_pct: float
    add_r_multiples: tuple[float, ...]
    add_size_multipliers: tuple[float, ...]
    trail_r_multiple: float = 1.0


@dataclass(frozen=True, slots=True)
class SignalerConfig:
    signal_kind: str = "manual"
    ema_fast: int = 9
    ema_slow: int = 21
    interval_signal: str = "1h"
    ema_regime: int = 200
    interval_regime: str = "4h"


@dataclass(frozen=True, slots=True)
class BotConfig:
    name: str
    symbol: str
    start: str
    end: str
    signaler: SignalerConfig
    account: Account
    grid: GridConfig | None
    events: tuple[Event, ...]
    raw: dict[str, Any]
    data: Any | None = None
    opp_executor: bool = False
    pbot: PbotConfig | None = None


def validate_params(raw: dict[str, Any]) -> None:
    general = require_section(raw, "general")
    require_text(general, "symbol")
    require_text(general, "start")
    require_text(general, "end")
    optional_bool(general, "opp_executor", False)

    signaler = require_section(raw, "signaler")
    signal_kind = require_text(signaler, "signal_kind")
    if signal_kind not in SIGNALER_KINDS:
        raise RuntimeError(f"unsupported signal_kind: {signal_kind}")

    executor = require_section(raw, "executor")
    executor_kind = require_text(executor, "executor_kind")
    if executor_kind not in EXECUTOR_KINDS:
        raise RuntimeError(f"unsupported executor_kind: {executor_kind}")

    account = require_section(raw, "account")
    require_number(account, "starting_equity")
    require_number(account, "maker_fee_pct")
    require_number(account, "taker_fee_pct")

    if "data" in raw:
        data = require_section(raw, "data")
        require_text(data, "source")
        require_text(data, "data_root")
        require_text(data, "timeframe")
    elif not raw.get("events"):
        raise RuntimeError("missing [data] or [[events]]")


def resolve_template(path: str | Path, template_dir: Path = TEMPLATE_DIR) -> Path:
    item = Path(path)
    if item.is_absolute() and item.exists():
        return item.resolve()
    candidate = template_dir / item.name if item.parent == Path(".") else item
    if candidate.exists():
        return candidate.resolve()
    if item.exists():
        return item.resolve()
    raise FileNotFoundError(f"template not found: {path}")


def load_bot_config(path: Path) -> BotConfig:
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    validate_params(raw)
    general = require_section(raw, "general")
    executor_kind = require_text(require_section(raw, "executor"), "executor_kind")
    signaler = parse_signaler(raw)
    account = require_section(raw, "account")
    grid = parse_grid(raw) if executor_kind == "grid" else None
    pbot = parse_pbot(raw) if executor_kind == "pbot" else None
    events = raw.get("events")
    data = raw.get("data")
    symbol = require_text(general, "symbol")
    data_config = parse_data(data) if data is not None else None
    side = grid.side if grid is not None else require_pbot_config(pbot).side
    if isinstance(events, list) and events:
        loaded_events = tuple(parse_event(row, index) for index, row in enumerate(events))
    elif data_config is not None:
        from .data import load_events

        loaded_events = load_events(symbol, require_text(general, "start"), require_text(general, "end"), side, data_config, signaler.signal_kind == "manual")
    else:
        raise RuntimeError("at least one [[events]] row or a [data] section is required")
    name = str(general.get("name") or f"{symbol.lower()} {side} {executor_kind}")
    bot = BotConfig(
        name=name,
        symbol=symbol,
        start=require_text(general, "start"),
        end=require_text(general, "end"),
        signaler=signaler,
        account=Account(
            name=str(account.get("name") or "sim"),
            starting_equity=require_number(account, "starting_equity"),
            maker_fee_pct=require_number(account, "maker_fee_pct"),
            taker_fee_pct=require_number(account, "taker_fee_pct"),
            slippage_pct=float(account.get("slippage_pct") or 0.0),
            leverage=float(account.get("leverage") or 1.0),
        ),
        grid=grid,
        pbot=pbot,
        events=loaded_events,
        raw=raw,
        data=data_config,
        opp_executor=optional_bool(general, "opp_executor", False),
    )
    return bot


def parse_signaler(raw: dict[str, Any]) -> SignalerConfig:
    signaler = require_section(raw, "signaler")
    kind = require_text(signaler, "signal_kind")
    row = optional_child_section(signaler, kind)
    ema_fast = int(row.get("ema_fast") or 9)
    ema_slow = int(row.get("ema_slow") or 21)
    interval_signal = str(row.get("interval_signal") or "1h")
    ema_regime = int(row.get("ema_regime") or 200)
    interval_regime = str(row.get("interval_regime") or "4h")
    return SignalerConfig(kind, ema_fast, ema_slow, interval_signal, ema_regime, interval_regime)


def parse_grid(raw: dict[str, Any]) -> GridConfig:
    executor = require_section(raw, "executor")
    executor_kind = require_text(executor, "executor_kind")
    if executor_kind != "grid":
        raise RuntimeError(f"unsupported executor_kind: {executor_kind}")
    grid = child_section(executor, "executor", "grid")
    return GridConfig(
        side=require_text(grid, "side"),
        entry_price=require_number(grid, "entry_price"),
        investment=require_number(grid, "investment"),
        sigdir_pct=require_number(grid, "sigdir_pct"),
        oppdir_pct=require_number(grid, "oppdir_pct"),
        levels=require_int(grid, "levels"),
        reserve_pct=float(grid.get("reserve_pct", 5.0)),
    )


def parse_pbot(raw: dict[str, Any]) -> PbotConfig:
    executor = require_section(raw, "executor")
    pbot = child_section(executor, "executor", "pbot")
    return PbotConfig(
        side=require_text(pbot, "side"),
        entry_price=require_number(pbot, "entry_price"),
        investment=require_number(pbot, "investment"),
        risk_pct=require_number(pbot, "risk_pct"),
        stop_loss_pct=require_number(pbot, "stop_loss_pct"),
        add_r_multiples=number_tuple(pbot.get("add_r_multiples"), "add_r_multiples"),
        add_size_multipliers=number_tuple(pbot.get("add_size_multipliers"), "add_size_multipliers"),
        trail_r_multiple=float(pbot.get("trail_r_multiple", 1.0)),
    )


def require_grid_config(config: BotConfig | GridConfig | None) -> GridConfig:
    if isinstance(config, GridConfig):
        return config
    if isinstance(config, BotConfig) and config.grid is not None:
        return config.grid
    raise RuntimeError("missing grid config")


def require_pbot_config(config: BotConfig | PbotConfig | None) -> PbotConfig:
    if isinstance(config, PbotConfig):
        return config
    if isinstance(config, BotConfig) and config.pbot is not None:
        return config.pbot
    raise RuntimeError("missing pbot config")


def executor_side(config: BotConfig) -> str:
    if config.grid is not None:
        return config.grid.side
    return require_pbot_config(config).side


def executor_entry_price(config: BotConfig) -> float:
    if config.grid is not None:
        return config.grid.entry_price
    return require_pbot_config(config).entry_price


def executor_investment(config: BotConfig) -> float:
    if config.grid is not None:
        return config.grid.investment
    return require_pbot_config(config).investment


def parse_event(row: Any, index: int) -> Event:
    if not isinstance(row, dict):
        raise RuntimeError("[[events]] rows must be tables")
    kind = require_text(row, "kind")
    ts = require_int(row, "ts")
    if kind == "quote":
        return Event(kind, ts, bid=require_number(row, "bid"), ask=require_number(row, "ask"))
    if kind == "signal":
        return Event(
            kind,
            ts,
            bid=float(row.get("bid") or 0.0),
            ask=float(row.get("ask") or 0.0),
            side=require_text(row, "side"),
            signal_id=str(row.get("signal_id") or f"sig:{index}"),
            crossover_bar_ts=int(row.get("crossover_bar_ts") or 0),
            signal_bar_ts=int(row.get("signal_bar_ts") or ts),
        )
    raise RuntimeError(f"unsupported event kind: {kind}")


def parse_data(row: Any) -> Any:
    if not isinstance(row, dict):
        raise RuntimeError("[data] must be a table")
    from .data import DataConfig

    return DataConfig(
        source=require_text(row, "source"),
        data_root=Path(require_text(row, "data_root")),
        timeframe=require_text(row, "timeframe"),
    )


def require_section(data: dict[str, Any], name: str) -> dict[str, Any]:
    value = data.get(name)
    if not isinstance(value, dict):
        raise RuntimeError(f"missing [{name}]")
    return value


def child_section(data: dict[str, Any], parent: str, name: str) -> dict[str, Any]:
    value = data.get(name)
    if not isinstance(value, dict):
        raise RuntimeError(f"missing [{parent}.{name}]")
    return value


def optional_child_section(data: dict[str, Any], name: str) -> dict[str, Any]:
    value = data.get(name)
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise RuntimeError(f"[{name}] must be a table")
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


def number_tuple(value: Any, key: str) -> tuple[float, ...]:
    if not isinstance(value, list) or not value:
        raise RuntimeError(f"missing {key}")
    output = []
    for item in value:
        if isinstance(item, bool) or not isinstance(item, int | float):
            raise RuntimeError(f"{key} must contain numbers")
        output.append(float(item))
    return tuple(output)


def optional_bool(data: dict[str, Any], key: str, default: bool) -> bool:
    value = data.get(key, default)
    if not isinstance(value, bool):
        raise RuntimeError(f"{key} must be true or false")
    return value
