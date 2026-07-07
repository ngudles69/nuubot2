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
    upper_pct: float
    lower_pct: float
    levels: int
    reserve_pct: float = 5.0


@dataclass(frozen=True, slots=True)
class SignalerConfig:
    signal_kind: str = "manual"
    fast: int = 9
    slow: int = 21


@dataclass(frozen=True, slots=True)
class BotConfig:
    name: str
    symbol: str
    start: str
    end: str
    signaler: SignalerConfig
    account: Account
    grid: GridConfig
    events: tuple[Event, ...]
    raw: dict[str, Any]
    data: Any | None = None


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
    general = require_section(raw, "general")
    signaler = parse_signaler(raw.get("signaler"))
    account = require_section(raw, "account")
    grid = require_section(raw, "grid")
    events = raw.get("events")
    data = raw.get("data")
    symbol = require_text(general, "symbol")
    grid_config = GridConfig(
        side=require_text(grid, "side"),
        entry_price=require_number(grid, "entry_price"),
        investment=require_number(grid, "investment"),
        upper_pct=require_number(grid, "upper_pct"),
        lower_pct=require_number(grid, "lower_pct"),
        levels=require_int(grid, "levels"),
        reserve_pct=float(grid.get("reserve_pct", 5.0)),
    )
    data_config = parse_data(data) if data is not None else None
    if isinstance(events, list) and events:
        loaded_events = tuple(parse_event(row, index) for index, row in enumerate(events))
    elif data_config is not None:
        from .data import load_events

        loaded_events = load_events(symbol, require_text(general, "start"), require_text(general, "end"), grid_config.side, data_config, signaler.signal_kind == "manual")
    else:
        raise RuntimeError("at least one [[events]] row or a [data] section is required")
    name = str(general.get("name") or f"{symbol.lower()} {require_text(grid, 'side')} grid")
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
        grid=grid_config,
        events=loaded_events,
        raw=raw,
        data=data_config,
    )
    return bot


def parse_signaler(row: Any) -> SignalerConfig:
    if row is None:
        return SignalerConfig()
    if not isinstance(row, dict):
        raise RuntimeError("[signaler] must be a table")
    kind = str(row.get("signal_kind") or "manual")
    fast = int(row.get("fast") or 9)
    slow = int(row.get("slow") or 21)
    if kind not in {"manual", "emacross"}:
        raise RuntimeError(f"unsupported signaler: {kind}")
    if fast <= 0 or slow <= 0 or fast >= slow:
        raise RuntimeError("emacross requires 0 < fast < slow")
    return SignalerConfig(kind, fast, slow)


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
