from __future__ import annotations

import argparse
from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime
import json
from pathlib import Path
import sqlite3
import tomllib
from types import SimpleNamespace
from typing import Any

from .account import Account
from .account_series import account_series
from .chart import chart_settings, executor_display, price_axis
from .config import BotConfig, Event, parse_data, parse_grid, parse_pbot, parse_pyramidbot, parse_signaler, parse_tradebot
from .executor_registry import executor_family
from .fill import Fill
from .ledger import Ledger
from .order import Order
from .position import Position
from .report import executor_payload, executor_stats, report_html, stats_row
from .runner import ExecutorRuntime


DEFAULT_SWEEPRUN_ROOT = Path("workspace/research/gridsim/sweepruns")
DEFAULT_OUTPUT_ROOT = Path("workspace/research/gridsim/analysis/botruns")

STANDARD_FAILURE_CATEGORIES = (
    "expected_loss",
    "signal_no_followthrough",
    "whipsaw_crossback",
    "regime_mismatch",
    "low_momentum_chop",
    "stop_too_tight",
    "target_too_far",
    "exit_too_early",
    "exit_too_late",
    "risk_sizing_issue",
    "execution_slippage",
    "fee_drag",
    "data_or_model_issue",
    "wrong_assumption",
    "unknown",
)

BOTRUN_REVIEW_COLUMNS = {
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
}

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


@dataclass(slots=True)
class FocusedRunOutput:
    config: BotConfig
    plan: object
    ledger: Ledger
    events: list[dict[str, object]]
    executor_name: str
    executor_title: str
    signals: list[Event]
    signaler_rows: tuple[dict[str, object], ...]

    def executors(self) -> list[ExecutorRuntime]:
        return [ExecutorRuntime(self.executor_name, self.executor_title, self.plan, self.ledger, self.events)]


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="botrun-analysis")
    parser.add_argument("sweeprun", help="Sweeprun id, for example sr_15_2")
    parser.add_argument("botrun", type=int, help="1-based botrun number inside the selected executor")
    parser.add_argument("--executor-index", type=int, default=1)
    parser.add_argument("--sweeprun-root", type=Path, default=DEFAULT_SWEEPRUN_ROOT)
    parser.add_argument("--output-root", type=Path, default=DEFAULT_OUTPUT_ROOT)
    parser.add_argument("--context-candles", type=int, default=10)
    parser.add_argument("--analysis-status", default="")
    parser.add_argument("--failure-category", default="")
    parser.add_argument("--failure-subcategory", default="")
    parser.add_argument("--failure-tags-json", default="")
    parser.add_argument("--set-failure-reason", default="", help="Persist this reason to the selected botrun and its positions")
    parser.add_argument("--failure-description", default="")
    parser.add_argument("--wrong-assumption", default="")
    parser.add_argument("--what-could-be-done", default="")
    parser.add_argument("--suggested-action", default="")
    parser.add_argument("--review-confidence", type=float)
    parser.add_argument("--reviewed-by", default="")
    args = parser.parse_args(argv)

    annotations = annotation_args(
        analysis_status=args.analysis_status,
        failure_category=args.failure_category,
        failure_subcategory=args.failure_subcategory,
        failure_tags_json=args.failure_tags_json,
        failure_reason=args.set_failure_reason,
        failure_description=args.failure_description,
        wrong_assumption=args.wrong_assumption,
        what_could_be_done=args.what_could_be_done,
        suggested_action=args.suggested_action,
        review_confidence=args.review_confidence,
        reviewed_by=args.reviewed_by,
    )
    result = extract_botrun(
        args.sweeprun_root / args.sweeprun,
        args.botrun,
        executor_index=args.executor_index,
        output_root=args.output_root,
        context_candles=args.context_candles,
        annotations=annotations,
    )
    print(json.dumps(result, indent=2))


def extract_botrun(
    run_dir: Path,
    botrun_index: int,
    *,
    executor_index: int = 1,
    output_root: Path = DEFAULT_OUTPUT_ROOT,
    context_candles: int = 10,
    annotations: dict[str, object] | None = None,
) -> dict[str, object]:
    run_id = run_dir.name
    payload_path = run_dir / f"{run_id}.json"
    db_path = run_dir / f"{run_id}.db"
    if not payload_path.exists():
        raise FileNotFoundError(f"missing sweeprun json: {payload_path}")
    if not db_path.exists():
        raise FileNotFoundError(f"missing sweeprun db: {db_path}")

    payload = json.loads(payload_path.read_text(encoding="utf-8"))
    executor_rows = payload.get("executors")
    if not isinstance(executor_rows, list) or executor_index < 1 or executor_index > len(executor_rows):
        raise RuntimeError(f"executor_index {executor_index} not available in {run_id}")
    executor_row = executor_rows[executor_index - 1]
    if not isinstance(executor_row, dict):
        raise RuntimeError(f"invalid executor row {executor_index} in {run_id}")
    botruns = executor_row.get("botruns")
    if not isinstance(botruns, list) or botrun_index < 1 or botrun_index > len(botruns):
        raise RuntimeError(f"botrun {botrun_index} not available for executor {executor_index} in {run_id}")
    botrun = botruns[botrun_index - 1]
    if not isinstance(botrun, dict):
        raise RuntimeError(f"invalid botrun {botrun_index} in {run_id}")

    start_ts = int(botrun["ts_start"])
    stop_ts = int(botrun["ts_stop"])
    annotations = annotations or {}
    failure_reason = str(annotations.get("failure_reason") or "")
    executor_name = str(executor_row.get("name") or botrun.get("bot") or f"executor-{executor_index}")
    executor_title = str(executor_row.get("title") or botrun.get("executor") or f"Executor {executor_index}")
    events = lifecycle_events(payload, executor_name, executor_title, start_ts, stop_ts)
    if not events:
        events = synthesize_lifecycle_events(botrun, executor_name, executor_title)
    start_event = next((event for event in events if event.get("kind") == "executor_start"), events[0])

    chart_views = sliced_chart_views(payload, start_ts, stop_ts, context_candles)
    default_view = chart_views.get("1h") or next(iter(chart_views.values()))
    signaler_rows = tuple(sliced_signaler_rows(payload, start_ts, stop_ts, context_candles))
    botrun_annotation = upsert_botrun_annotation(db_path, executor_index, botrun_index, botrun, annotations)
    config = focused_config(run_dir, payload, botrun, chart_quote_events(default_view), start_ts, stop_ts)
    ledger, raw_positions, raw_orders, raw_fills = focused_ledger(
        db_path,
        executor_index,
        start_ts,
        stop_ts,
        failure_reason=failure_reason,
    )
    ledger.account = config.account
    plan = plan_from_event(start_event, config)
    output = FocusedRunOutput(
        config=config,
        plan=plan,
        ledger=ledger,
        events=events,
        executor_name=executor_name,
        executor_title=executor_title,
        signals=signals_from_payload(payload, start_ts, stop_ts, context_candles),
        signaler_rows=signaler_rows,
    )
    chart = focused_chart_payload(output, chart_views)
    focused_payload: dict[str, object] = {
        "schema": 1,
        "kind": "botrun_analysis",
        "created_at": datetime.now(UTC).isoformat(),
        "run_id": f"{run_id}-executor{executor_index}-botrun{botrun_index}",
        "source_run_id": run_id,
        "source_json": str(payload_path),
        "source_db": str(db_path),
        "executor_index": executor_index,
        "executor_name": executor_name,
        "executor_title": executor_title,
        "botrun_index": botrun_index,
        "botrun": botrun,
        "botrun_annotation": botrun_annotation,
        "standard_failure_categories": list(STANDARD_FAILURE_CATEGORIES),
        "config": config.raw,
        "original_config": payload.get("config", {}),
        "stats": stats_row(output),  # type: ignore[arg-type]
        "executors": executor_payload(output),  # type: ignore[arg-type]
        "executor_stats": executor_stats(output, output.executors()[0]),  # type: ignore[arg-type]
        "events": [{"executor": executor_name, "executor_title": executor_title, **event} for event in events],
        "signals": [signal_to_row(signal) for signal in output.signals],
        "signaler_rows": list(signaler_rows),
        "positions": raw_positions,
        "orders": raw_orders,
        "fills": raw_fills,
        "chart": chart,
        "context_candles": context_candles,
    }
    output_dir = output_root / run_id
    output_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{run_id}_executor{executor_index}_botrun{botrun_index}"
    json_path = output_dir / f"{stem}.json"
    html_path = output_dir / f"{stem}.html"
    focused_payload["json_file"] = json_path.name
    focused_payload["report_file"] = html_path.name
    json_path.write_text(json.dumps(focused_payload, indent=2), encoding="utf-8")
    html_path.write_text(report_html(output, focused_payload), encoding="utf-8")  # type: ignore[arg-type]
    return {
        "json": str(json_path),
        "html": str(html_path),
        "positions": len(raw_positions),
        "orders": len(raw_orders),
        "fills": len(raw_fills),
        "events": len(events),
        "signaler_rows": len(signaler_rows),
    }


def focused_config(run_dir: Path, payload: dict[str, Any], botrun: dict[str, Any], events: tuple[Event, ...], start_ts: int, stop_ts: int) -> BotConfig:
    config_file = str(payload.get("config_file") or "config.toml")
    config_path = run_dir / config_file
    raw = tomllib.loads(config_path.read_text(encoding="utf-8")) if config_path.exists() else deepcopy(payload.get("config", {}))
    raw = deepcopy(raw)
    general = raw.setdefault("general", {})
    general["name"] = f"{general.get('name', run_dir.name)} {botrun.get('botrun_id', 'botrun')}"
    general["start"] = iso_ms(start_ts)
    general["end"] = iso_ms(stop_ts)
    account_row = raw.get("account") if isinstance(raw.get("account"), dict) else {}
    executor_kind = str(raw.get("executor", {}).get("executor_kind", ""))
    family = executor_family(executor_kind)
    grid = parse_grid(raw) if family == "grid" else None
    pbot = parse_pbot(raw) if family == "pbot" else None
    tradebot = parse_tradebot(raw) if family == "tradebot" else None
    pyramidbot = parse_pyramidbot(raw) if family == "pyramidbot" else None
    return BotConfig(
        name=str(general.get("name") or run_dir.name),
        symbol=str(general.get("symbol") or payload.get("config", {}).get("general", {}).get("symbol") or ""),
        start=str(general["start"]),
        end=str(general["end"]),
        signaler=parse_signaler(raw),
        account=Account(
            name=str(account_row.get("name") or "research"),
            starting_equity=float(account_row.get("starting_equity") or 10_000),
            maker_fee_pct=float(account_row.get("maker_fee_pct") or 0.0),
            taker_fee_pct=float(account_row.get("taker_fee_pct") or 0.0),
            slippage_pct=float(account_row.get("slippage_pct") or 0.0),
            leverage=float(account_row.get("leverage") or 1.0),
        ),
        grid=grid,
        pbot=pbot,
        tradebot=tradebot,
        pyramidbot=pyramidbot,
        events=events,
        raw=raw,
        data=parse_data(raw.get("data")) if isinstance(raw.get("data"), dict) else None,
        opp_executor=False,
    )


def annotation_args(
    *,
    analysis_status: str = "",
    failure_category: str = "",
    failure_subcategory: str = "",
    failure_tags_json: str = "",
    failure_reason: str = "",
    failure_description: str = "",
    wrong_assumption: str = "",
    what_could_be_done: str = "",
    suggested_action: str = "",
    review_confidence: float | None = None,
    reviewed_by: str = "",
) -> dict[str, object]:
    annotations: dict[str, object] = {}
    for key, value in {
        "analysis_status": analysis_status,
        "failure_category": failure_category,
        "failure_subcategory": failure_subcategory,
        "failure_reason": failure_reason,
        "failure_description": failure_description,
        "wrong_assumption": wrong_assumption,
        "what_could_be_done": what_could_be_done,
        "suggested_action": suggested_action,
        "reviewed_by": reviewed_by,
    }.items():
        if value:
            annotations[key] = value
    if failure_category and failure_category not in STANDARD_FAILURE_CATEGORIES:
        raise RuntimeError(f"unknown failure category: {failure_category}")
    if failure_tags_json:
        parsed = json.loads(failure_tags_json)
        if not isinstance(parsed, list):
            raise RuntimeError("--failure-tags-json must be a JSON list")
        annotations["failure_tags_json"] = json.dumps(parsed, separators=(",", ":"))
    if review_confidence is not None:
        annotations["review_confidence"] = review_confidence
    if annotations:
        annotations.setdefault("analysis_status", "reviewed")
        annotations["reviewed_at"] = datetime.now(UTC).isoformat()
    return annotations


def upsert_botrun_annotation(
    db_path: Path,
    executor_index: int,
    botrun_index: int,
    botrun: dict[str, Any],
    annotations: dict[str, object],
) -> dict[str, object]:
    with sqlite3.connect(db_path) as con:
        con.row_factory = sqlite3.Row
        ensure_botruns_table(con)
        ledger_row = con.execute("select ledger_id from ledgers order by ledger_id limit 1 offset ?", (executor_index - 1,)).fetchone()
        if ledger_row is None:
            raise RuntimeError(f"executor ledger {executor_index} not found in {db_path}")
        ledger_id = int(ledger_row["ledger_id"])
        existing = con.execute(
            "select row_id from botruns where ledger_id = ? and botrun_index = ? order by row_id limit 1",
            (ledger_id, botrun_index),
        ).fetchone()
        if existing is None:
            con.execute(
                """
                insert into botruns (
                  ledger_id, botrun_index, botrun_id, side, reason, ts_start, ts_stop,
                  duration_seconds, investment, pnl, net_profit_pct, apr_pct, fees,
                  positions, orders, fills
                )
                values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    ledger_id,
                    botrun_index,
                    str(botrun.get("botrun_id") or f"botrun-{botrun_index}"),
                    str(botrun.get("side") or ""),
                    str(botrun.get("reason") or ""),
                    int(botrun.get("ts_start") or 0),
                    int(botrun.get("ts_stop") or 0),
                    float(botrun.get("duration_seconds") or 0.0),
                    float(botrun.get("investment") or 0.0),
                    float(botrun.get("pnl") or 0.0),
                    number_or_none(botrun.get("net_profit_pct")),
                    number_or_none(botrun.get("apr_pct")),
                    float(botrun.get("fees") or 0.0),
                    int(botrun.get("positions") or 0),
                    int(botrun.get("orders") or 0),
                    int(botrun.get("fills") or 0),
                ],
            )
        if annotations:
            update_columns = [key for key in annotations if key in BOTRUN_REVIEW_COLUMNS]
            if update_columns:
                con.execute(
                    f"""
                    update botruns
                    set {", ".join(f"{column} = ?" for column in update_columns)}
                    where ledger_id = ? and botrun_index = ?
                    """,
                    [annotations[column] for column in update_columns] + [ledger_id, botrun_index],
                )
        con.commit()
        row = con.execute(
            "select * from botruns where ledger_id = ? and botrun_index = ? order by row_id limit 1",
            (ledger_id, botrun_index),
        ).fetchone()
        return dict(row) if row is not None else {}


def ensure_botruns_table(con: sqlite3.Connection) -> None:
    con.execute(CREATE_BOTRUNS_SQL)
    columns = {row["name"] for row in con.execute("pragma table_info(botruns)")}
    for column, kind in BOTRUN_REVIEW_COLUMNS.items():
        if column not in columns:
            con.execute(f"alter table botruns add column {column} {kind}")


def number_or_none(value: object) -> float | None:
    return float(value) if isinstance(value, int | float) else None


def focused_ledger(
    db_path: Path,
    executor_index: int,
    start_ts: int,
    stop_ts: int,
    *,
    failure_reason: str = "",
) -> tuple[Ledger, list[dict[str, object]], list[dict[str, object]], list[dict[str, object]]]:
    with sqlite3.connect(db_path) as con:
        con.row_factory = sqlite3.Row
        ensure_position_reason_column(con)
        ledger_row = con.execute("select ledger_id from ledgers order by ledger_id limit 1 offset ?", (executor_index - 1,)).fetchone()
        if ledger_row is None:
            raise RuntimeError(f"executor ledger {executor_index} not found in {db_path}")
        ledger_id = int(ledger_row["ledger_id"])
        positions = [dict(row) for row in con.execute(
            """
            select *
            from positions
            where ledger_id = ?
              and opened_at >= ?
              and opened_at <= ?
            order by opened_at, position_id
            """,
            (ledger_id, start_ts, stop_ts),
        )]
        position_ids = [str(row["position_id"]) for row in positions]
        if failure_reason and position_ids:
            placeholders = ",".join("?" for _ in position_ids)
            con.execute(
                f"update positions set trade_failure_reason = ? where ledger_id = ? and position_id in ({placeholders})",
                [failure_reason, ledger_id, *position_ids],
            )
            con.commit()
            for row in positions:
                row["trade_failure_reason"] = failure_reason
        orders = rows_for_ids(con, "orders", ledger_id, position_ids, "order_id")
        order_ids = [int(row["order_id"]) for row in orders]
        fills = fill_rows(con, ledger_id, position_ids, order_ids)

    account = Account("focused", 10_000, 0.0, 0.0)
    ledger = Ledger(account)
    ledger.positions = {
        str(row["position_id"]): Position(
            position_id=str(row["position_id"]),
            side=str(row["side"]),
            level=int(row["level"]),
            qty=float(row["qty"]),
            cash=float(row["cash"]),
            status=str(row["status"]),
            opened_at=int(row["opened_at"]) if row.get("opened_at") is not None else None,
            closed_at=int(row["closed_at"]) if row.get("closed_at") is not None else None,
            trade_failure_reason=str(row.get("trade_failure_reason") or ""),
        )
        for row in positions
    }
    ledger.orders = [
        Order(
            order_id=int(row["order_id"]),
            position_id=str(row["position_id"]),
            role=str(row["role"]),
            side=str(row["side"]),
            order_type=str(row["order_type"]),
            level=int(row["level"]),
            qty=float(row["qty"]),
            price=float(row["price"]),
            status=str(row["status"]),
        )
        for row in orders
    ]
    ledger.fills = [
        Fill(
            fill_id=int(row["fill_id"]),
            order_id=int(row["order_id"]),
            position_id=str(row["position_id"]),
            side=str(row["side"]),
            qty=float(row["qty"]),
            price=float(row["price"]),
            fee=float(row["fee"]),
            liquidity=str(row["liquidity"]),
            ts=int(row["ts"]),
        )
        for row in fills
    ]
    return ledger, positions, orders, fills


def ensure_position_reason_column(con: sqlite3.Connection) -> None:
    columns = {row["name"] for row in con.execute("pragma table_info(positions)")}
    if "trade_failure_reason" not in columns:
        con.execute("alter table positions add column trade_failure_reason text not null default ''")


def rows_for_ids(con: sqlite3.Connection, table: str, ledger_id: int, position_ids: list[str], order_by: str) -> list[dict[str, object]]:
    if not position_ids:
        return []
    placeholders = ",".join("?" for _ in position_ids)
    return [dict(row) for row in con.execute(
        f"""
        select *
        from {table}
        where ledger_id = ?
          and position_id in ({placeholders})
        order by {order_by}
        """,
        [ledger_id, *position_ids],
    )]


def fill_rows(con: sqlite3.Connection, ledger_id: int, position_ids: list[str], order_ids: list[int]) -> list[dict[str, object]]:
    clauses = []
    params: list[object] = [ledger_id]
    if position_ids:
        clauses.append(f"position_id in ({','.join('?' for _ in position_ids)})")
        params.extend(position_ids)
    if order_ids:
        clauses.append(f"order_id in ({','.join('?' for _ in order_ids)})")
        params.extend(order_ids)
    if not clauses:
        return []
    return [dict(row) for row in con.execute(
        f"""
        select *
        from fills
        where ledger_id = ?
          and ({" or ".join(clauses)})
        order by ts, fill_id
        """,
        params,
    )]


def lifecycle_events(payload: dict[str, Any], executor_name: str, executor_title: str, start_ts: int, stop_ts: int) -> list[dict[str, object]]:
    events = payload.get("events") if isinstance(payload.get("events"), list) else []
    output = []
    for event in events:
        if not isinstance(event, dict):
            continue
        if event.get("executor") not in {executor_name, None} and event.get("executor_title") != executor_title:
            continue
        ts = int(event.get("ts") or 0)
        if start_ts <= ts <= stop_ts:
            row = dict(event)
            row.pop("executor", None)
            row.pop("executor_title", None)
            output.append(row)
    return sorted(output, key=lambda row: int(row.get("ts") or 0))


def synthesize_lifecycle_events(botrun: dict[str, Any], executor_name: str, executor_title: str) -> list[dict[str, object]]:
    _ = executor_name, executor_title
    return [
        {"kind": "executor_start", "ts": int(botrun["ts_start"]), "side": botrun.get("side", ""), "entry": 0.0, "levels": []},
        {"kind": "executor_stop", "ts": int(botrun["ts_stop"]), "side": botrun.get("side", ""), "reason": botrun.get("reason", "")},
    ]


def plan_from_event(event: dict[str, object], config: BotConfig) -> object:
    side = str(event.get("side") or "")
    levels = [float(value) for value in event.get("levels", [])] if isinstance(event.get("levels"), list) else []
    entry = float(event.get("entry") or (levels[len(levels) // 2] if levels else 0.0))
    lower = float(event.get("lower") or (min(levels) if levels else entry))
    upper = float(event.get("upper") or (max(levels) if levels else entry))
    investment = 0.0
    reserve_pct = 0.0
    if config.grid is not None:
        investment = config.grid.investment
        reserve_pct = config.grid.reserve_pct
    elif config.pbot is not None:
        investment = config.pbot.investment
    elif config.pyramidbot is not None:
        investment = config.pyramidbot.investment
    elif config.tradebot is not None:
        investment = config.tradebot.investment
    active_levels = max(1, len(levels) - 2)
    per_level_notional = investment * (1 - reserve_pct / 100) / active_levels if investment else 0.0
    return SimpleNamespace(
        side=side,
        entry_price=entry,
        lower=lower,
        upper=upper,
        levels=levels,
        per_level_notional=per_level_notional,
        current_level=1,
    )


def sliced_chart_views(payload: dict[str, Any], start_ts: int, stop_ts: int, context_candles: int) -> dict[str, dict[str, Any]]:
    chart = payload.get("chart") if isinstance(payload.get("chart"), dict) else {}
    source_views = chart.get("views") if isinstance(chart.get("views"), dict) else {"1h": chart}
    views: dict[str, dict[str, Any]] = {}
    for key, view in source_views.items():
        if not isinstance(view, dict):
            continue
        rows = view.get("ohlcv") if isinstance(view.get("ohlcv"), list) else []
        selected = slice_rows(rows, start_ts, stop_ts, context_candles)
        if not selected:
            continue
        views[str(key)] = {
            "timeframe": str(view.get("timeframe") or key),
            "label": str(view.get("label") or key),
            "ohlcv": selected,
        }
    if not views:
        raise RuntimeError("no chart rows available for focused botrun window")
    return views


def focused_chart_payload(output: FocusedRunOutput, views: dict[str, dict[str, Any]]) -> dict[str, Any]:
    rendered: dict[str, dict[str, Any]] = {}
    executor = output.executors()[0]
    for key, view in views.items():
        rows = list(view["ohlcv"])
        quote_ts = [int(row["ts"]) for row in rows]
        display = executor_display(output, executor, rows, quote_ts)  # type: ignore[arg-type]
        account = account_series(rows, output.config.account.starting_equity, output.ledger)
        rendered[key] = {
            "timeframe": view["timeframe"],
            "label": view["label"],
            "categories": [row["time"] for row in rows],
            "ohlcv": rows,
            "candles": [[row["open"], row["close"], row["low"], row["high"]] for row in rows],
            "volumes": [row.get("volume", 0.0) for row in rows],
            "price_axis": price_axis(rows, display),
            "panels": [{"name": output.executor_name, "title": output.executor_title, "bot": output.executor_name}],
            "bots": {
                output.executor_name: {
                    "positions": [position.to_row() for position in output.ledger.positions.values()],
                    "orders": [order.to_row() for order in output.ledger.orders],
                    "fills": [fill.to_row() for fill in output.ledger.fills],
                    "chart_display": display,
                    "balance": account["balance"],
                    "equity": account["equity"],
                }
            },
        }
    default_key = "1h" if "1h" in rendered else next(iter(rendered))
    return {
        **rendered[default_key],
        "settings": chart_settings(),
        "default_timeframe": default_key,
        "timeframes": [{"id": key, "label": view["label"], "candles": len(view["ohlcv"])} for key, view in rendered.items()],
        "views": rendered,
    }


def slice_rows(rows: list[Any], start_ts: int, stop_ts: int, context: int) -> list[dict[str, Any]]:
    clean = [dict(row) for row in rows if isinstance(row, dict) and row.get("ts") is not None]
    if not clean:
        return []
    start_index = next((index for index, row in enumerate(clean) if int(row["ts"]) >= start_ts), len(clean) - 1)
    stop_index = next((index for index, row in reversed(list(enumerate(clean))) if int(row["ts"]) <= stop_ts), start_index)
    left = max(0, min(start_index, stop_index) - context)
    right = min(len(clean), max(start_index, stop_index) + context + 1)
    return clean[left:right]


def sliced_signaler_rows(payload: dict[str, Any], start_ts: int, stop_ts: int, context: int) -> list[dict[str, object]]:
    rows = payload.get("signaler_rows") if isinstance(payload.get("signaler_rows"), list) else []
    clean = [dict(row) for row in rows if isinstance(row, dict) and row.get("event_ts_us") is not None]
    if not clean:
        return []
    start_us = start_ts * 1000
    stop_us = stop_ts * 1000
    start_index = next((index for index, row in enumerate(clean) if int(row["event_ts_us"]) >= start_us), len(clean) - 1)
    stop_index = next((index for index, row in reversed(list(enumerate(clean))) if int(row["event_ts_us"]) <= stop_us), start_index)
    left = max(0, min(start_index, stop_index) - context)
    right = min(len(clean), max(start_index, stop_index) + context + 1)
    return clean[left:right]


def signals_from_payload(payload: dict[str, Any], start_ts: int, stop_ts: int, context: int) -> list[Event]:
    rows = payload.get("signals") if isinstance(payload.get("signals"), list) else []
    margin_ms = context * 3_600_000
    signals = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        ts = int(row.get("ts") or 0)
        if start_ts - margin_ms <= ts <= stop_ts + margin_ms:
            signals.append(
                Event(
                    "signal",
                    ts,
                    bid=float(row.get("bid") or 0.0),
                    ask=float(row.get("ask") or 0.0),
                    side=str(row.get("side") or ""),
                    signal_id=str(row.get("signal_id") or ""),
                    crossover_bar_ts=int(row.get("crossover_bar_ts") or 0),
                    signal_bar_ts=int(row.get("signal_bar_ts") or ts),
                    atr=float(row.get("atr") or 0.0),
                    action=str(row.get("action") or ""),
                    payload=dict(row.get("payload")) if isinstance(row.get("payload"), dict) else {},
                )
            )
    return signals


def chart_quote_events(view: dict[str, Any]) -> tuple[Event, ...]:
    return tuple(
        Event(
            "quote",
            ts=int(row["ts"]),
            bid=float(row.get("bid", row.get("close", 0.0))),
            ask=float(row.get("ask", row.get("close", 0.0))),
        )
        for row in view.get("ohlcv", [])
        if isinstance(row, dict)
    )


def signal_to_row(event: Event) -> dict[str, object]:
    return {
        "kind": event.kind,
        "ts": event.ts,
        "side": event.side,
        "signal_id": event.signal_id,
        "bid": event.bid,
        "ask": event.ask,
        "crossover_bar_ts": event.crossover_bar_ts,
        "signal_bar_ts": event.signal_bar_ts,
    }


def iso_ms(value: int) -> str:
    return datetime.fromtimestamp(value / 1000, UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3]


if __name__ == "__main__":
    main()
