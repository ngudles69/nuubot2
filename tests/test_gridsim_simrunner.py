from __future__ import annotations

from pathlib import Path
import sqlite3
import sys
import tempfile
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from research.gridsim.account import Account
from research.gridsim.botmanager import BotManager
from research.gridsim.config import Event, load_bot_config
from research.gridsim.ledger import Ledger
from research.gridsim.report import botruns_duration_seconds, drawdown_stats, executor_stats, write_result
from research.gridsim.runner_select import run_config
from research.gridsim.sweep import expand_sweep
from research.gridsim.simaccount import SimAccount
from research.gridsim.simrunner import SimRunner


def write_config(text: str) -> Path:
    path = Path(tempfile.mkdtemp()) / "config.toml"
    path.write_text(text.strip(), encoding="utf-8")
    return path


def sim_grid_config(*, opp: bool = False, same_ts_only: bool = False) -> str:
    quotes = """
[[events]]
kind = "quote"
ts = 1
bid = 100
ask = 100
"""
    if not same_ts_only:
        quotes += """

[[events]]
kind = "quote"
ts = 2
bid = 100
ask = 100
"""
    return f"""
[general]
name = "sim grid smoke"
symbol = "BTCUSDT"
start = "smoke"
end = "smoke"
opp_executor = {"true" if opp else "false"}

[signaler]
signal_kind = "manual"

[account]
name = "research"
starting_equity = 10000
maker_fee_pct = 0
taker_fee_pct = 0
slippage_pct = 0

[executor]
executor_kind = "simgridbot"

[executor.grid]
side = "long"
entry_price = 100
investment = 1000
sigdir_pct = 5
oppdir_pct = 5
levels = 5
reserve_pct = 0

[[events]]
kind = "signal"
ts = 1
side = "long"
signal_id = "sim-grid-long"

{quotes}
"""


def sim_tradebot_config(kind: str = "simtradebot", *, investment: float = 1000) -> str:
    return f"""
[general]
name = "{kind} smoke"
symbol = "BTCUSDT"
start = "smoke"
end = "smoke"
opp_executor = false

[signaler]
signal_kind = "manual"

[account]
name = "research"
starting_equity = 10000
maker_fee_pct = 0
taker_fee_pct = 0
slippage_pct = 0

[executor]
executor_kind = "{kind}"

[executor.tradebot]
side = "long"
entry_price = 100
investment = {investment}
risk_pct = 1
atr_multiple = 1
reward_r_multiple = 2
stop_r_multiple = 1
trail_stop = false
min_notional = 10

[[events]]
kind = "signal"
ts = 1
side = "long"
signal_id = "sim-trade-long"
atr = 2

[[events]]
kind = "quote"
ts = 2
bid = 100
ask = 100

[[events]]
kind = "quote"
ts = 3
bid = 104
ask = 104
"""


def sim_pbot_config() -> str:
    return """
[general]
name = "simpbot smoke"
symbol = "BTCUSDT"
start = "smoke"
end = "smoke"
opp_executor = false

[signaler]
signal_kind = "manual"

[account]
name = "research"
starting_equity = 10000
maker_fee_pct = 0
taker_fee_pct = 0
slippage_pct = 0

[executor]
executor_kind = "simpbot"

[executor.pbot]
side = "long"
entry_price = 100
investment = 1000
risk_pct = 0.25
stop_loss_pct = 2
add_r_multiples = [1]
add_size_multipliers = [1]
trail_r_multiple = 0.5

[[events]]
kind = "signal"
ts = 1
side = "long"
signal_id = "sim-pbot-long"

[[events]]
kind = "quote"
ts = 2
bid = 100
ask = 100

[[events]]
kind = "quote"
ts = 3
bid = 102
ask = 102

[[events]]
kind = "quote"
ts = 4
bid = 101
ask = 101
"""


def manual_sweep_raw(executor_kind: str = "simgridbot") -> dict[str, object]:
    return {
        "sweep": {
            "doc": "test sweep",
            "date_ranges": [{"label": "TEST-JAN", "start": "2021-01-01", "end": "2021-01-31"}],
        },
        "general": {
            "name": "test",
            "symbol": "BTCUSDT",
            "start": "2021-01-01",
            "end": "2021-01-31",
            "opp_executor": False,
        },
        "signaler": {"signal_kind": "manual"},
        "account": {"name": "research", "starting_equity": 10000, "maker_fee_pct": 0, "taker_fee_pct": 0, "slippage_pct": 0},
        "executor": {
            "executor_kind": executor_kind,
            "grid": {"side": "long", "entry_price": 100, "investment": 1000, "sigdir_pct": 5, "oppdir_pct": 5, "levels": 5},
        },
        "events": [
            {"kind": "signal", "ts": 1, "side": "long"},
            {"kind": "quote", "ts": 2, "bid": 100, "ask": 100},
        ],
    }


class SimAccountTests(unittest.TestCase):
    def executor(self) -> SimpleNamespace:
        account = Account("test", 10000, 0, 0)
        return SimpleNamespace(name="simgridbot", ledger=Ledger(account), events=[])

    def test_market_limit_stop_and_rejected_orders_are_account_owned(self) -> None:
        sim = SimAccount()
        executor = self.executor()
        sim.set_quote(Event("quote", 1, bid=99, ask=101))

        market = sim.place_order(executor, position_id="p1", role="entry", side="buy", order_type="market", level=0, qty=1, price=100)
        self.assertEqual(market.status, "filled")
        self.assertEqual(executor.ledger.fills[-1].price, 101)

        limit = sim.place_order(executor, position_id="p2", role="entry", side="buy", order_type="limit", level=0, qty=1, price=100)
        sim.process_quote(Event("quote", 2, bid=98, ask=99))
        self.assertEqual(limit.status, "filled")
        self.assertEqual(executor.ledger.fills[-1].price, 100)

        stop = sim.place_order(executor, position_id="p3", role="stop", side="sell", order_type="stop", level=0, qty=1, price=95, trigger_price=95)
        sim.process_quote(Event("quote", 3, bid=90, ask=91))
        self.assertEqual(stop.status, "filled")
        self.assertEqual(executor.ledger.fills[-1].price, 90)

        rejected = sim.place_order(executor, position_id="p4", role="entry", side="buy", order_type="market", level=0, qty=0.01, price=100, min_notional=10)
        self.assertEqual(rejected.status, "rejected")
        self.assertTrue(any(event["kind"] == "order_rejected" for event in executor.events))

    def test_snapshot_processing_defers_callback_orders_until_next_quote(self) -> None:
        sim = SimAccount()
        executor = self.executor()
        first = sim.place_order(executor, position_id="p1", role="entry", side="buy", order_type="limit", level=0, qty=1, price=100)

        def callback(row: object, order: object, fill: object) -> None:
            _ = fill
            sim.place_order(row, position_id="p2", role="entry", side="buy", order_type="limit", level=0, qty=1, price=100)

        sim.process_quote(Event("quote", 1, bid=98, ask=99), callback)
        self.assertEqual(first.status, "filled")
        self.assertEqual(len(executor.ledger.fills), 1)
        self.assertEqual(len(sim.open_orders), 1)

        sim.process_quote(Event("quote", 2, bid=98, ask=99), callback)
        self.assertEqual(len(executor.ledger.fills), 2)


class SimRunnerTests(unittest.TestCase):
    def test_botrun_drawdown_pct_uses_peak_at_drawdown_time(self) -> None:
        stats = drawdown_stats([-10, 110], 100)

        self.assertEqual(stats["max"], 10)
        self.assertEqual(stats["max_pct"], 10)

    def test_active_duration_merges_botrun_intervals(self) -> None:
        botruns = [
            {"ts_start": 0, "ts_stop": 1000},
            {"ts_start": 500, "ts_stop": 1500},
            {"ts_start": 3000, "ts_stop": 4000},
        ]

        self.assertEqual(botruns_duration_seconds(botruns), 2.5)

    def test_sim_kinds_parse_existing_family_sections(self) -> None:
        grid = load_bot_config(write_config(sim_grid_config()))
        pbot = load_bot_config(write_config(sim_pbot_config()))
        tradebot = load_bot_config(write_config(sim_tradebot_config()))

        self.assertEqual(grid.raw["executor"]["executor_kind"], "simgridbot")
        self.assertIsNotNone(grid.grid)
        self.assertEqual(pbot.raw["executor"]["executor_kind"], "simpbot")
        self.assertIsNotNone(pbot.pbot)
        self.assertEqual(tradebot.raw["executor"]["executor_kind"], "simtradebot")
        self.assertIsNotNone(tradebot.tradebot)

    def test_invalid_sim_config_uses_family_validation(self) -> None:
        bad = sim_pbot_config().replace("add_size_multipliers = [1]", "add_size_multipliers = [1, 2]")
        with self.assertRaises(RuntimeError):
            SimRunner(load_bot_config(write_config(bad))).run()

    def test_same_timestamp_signal_does_not_enter_on_that_quote(self) -> None:
        output = run_config(load_bot_config(write_config(sim_grid_config(same_ts_only=True))))

        self.assertEqual(output.ledger.fills, [])
        self.assertEqual([event for event in output.events if event["kind"] == "executor_start"], [])

    def test_pending_signal_enters_on_next_quote(self) -> None:
        output = run_config(load_bot_config(write_config(sim_grid_config())))
        starts = [event for event in output.events if event["kind"] == "executor_start"]

        self.assertEqual(starts[0]["ts"], 2)
        self.assertGreater(len(output.ledger.fills), 0)

    def test_simgridbot_opp_executor_preserves_output_contract(self) -> None:
        config = load_bot_config(write_config(sim_grid_config(opp=True)))
        output = run_config(config)
        executors = output.executors()

        self.assertEqual([row.name for row in executors], ["simgridbot", "bot2"])
        self.assertEqual([row.title for row in executors], ["Executor 1", "Executor 2"])
        self.assertTrue(all(row.ledger.fills for row in executors))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            result = write_result(root / "run", Path(config.raw.get("_path", "")) if False else write_config(sim_grid_config(opp=True)), output, ["test"], 0.0)
            self.assertEqual([row["name"] for row in result["executors"]], ["simgridbot", "bot2"])

            manager = BotManager(root / "grid.db", root)
            manager.init_db()
            manager.store_ledger(1, str(root / "run"), output)
            con = sqlite3.connect(root / "grid.db")
            try:
                self.assertEqual(con.execute("select count(*) from ledgers").fetchone()[0], 2)
                self.assertEqual(con.execute("select count(*) from fills").fetchone()[0], sum(len(row.ledger.fills) for row in executors))
            finally:
                con.close()

    def test_simtradebot_and_simpbot_write_reports_with_family_tables(self) -> None:
        for text, expected_name in ((sim_tradebot_config(), "simtradebot"), (sim_pbot_config(), "simpbot")):
            config_path = write_config(text)
            output = run_config(load_bot_config(config_path))
            with tempfile.TemporaryDirectory() as tmp:
                result = write_result(Path(tmp) / expected_name, config_path, output, ["test"], 0.0)
                html = (Path(tmp) / expected_name / result["report_file"]).read_text(encoding="utf-8")
            self.assertEqual(result["executors"][0]["name"], expected_name)
            self.assertIn("Configuration", html)

    def test_summary_apr_uses_configured_window_duration(self) -> None:
        path = write_config(
            """
[general]
name = "window apr"
symbol = "BTCUSDT"
start = "2021-01-01"
end = "2021-01-02"
opp_executor = false

[signaler]
signal_kind = "manual"

[account]
name = "research"
starting_equity = 10000
maker_fee_pct = 0
taker_fee_pct = 0
slippage_pct = 0

[executor]
executor_kind = "simtradebot"

[executor.tradebot]
side = "long"
entry_price = 100
investment = 1000
risk_pct = 1
atr_multiple = 1
reward_r_multiple = 2
stop_r_multiple = 1
trail_stop = false
min_notional = 10

[[events]]
kind = "signal"
ts = 1609459200000
side = "long"
signal_id = "window-apr"
atr = 2

[[events]]
kind = "quote"
ts = 1609459201000
bid = 100
ask = 100

[[events]]
kind = "quote"
ts = 1609545600000
bid = 104
ask = 104
"""
        )
        output = run_config(load_bot_config(path))
        stats = executor_stats(output, output.executors()[0])
        expected_apr = float(stats["net_profit_pct"]) * 365 / 2

        self.assertEqual(stats["apr_basis"], "window")
        self.assertEqual(stats["duration_seconds"], 172800.0)
        self.assertLess(float(stats["active_duration_seconds"]), float(stats["duration_seconds"]))
        self.assertAlmostEqual(float(stats["apr_pct"]), expected_apr)

    def test_report_drawdown_uses_bid_ask_not_midpoint(self) -> None:
        path = write_config(
            """
[general]
name = "wide spread drawdown"
symbol = "BTCUSDT"
start = "smoke"
end = "smoke"
opp_executor = false

[signaler]
signal_kind = "manual"

[account]
name = "research"
starting_equity = 10000
maker_fee_pct = 0
taker_fee_pct = 0
slippage_pct = 0

[executor]
executor_kind = "simtradebot"

[executor.tradebot]
side = "long"
entry_price = 100
investment = 1000
risk_pct = 1
atr_multiple = 1
reward_r_multiple = 2
stop_r_multiple = 1
trail_stop = false
min_notional = 10

[[events]]
kind = "signal"
ts = 1
side = "long"
signal_id = "wide"
atr = 100

[[events]]
kind = "quote"
ts = 2
bid = 100
ask = 100

[[events]]
kind = "quote"
ts = 3
bid = 90
ask = 110
""",
        )
        output = run_config(load_bot_config(path))
        stats = executor_stats(output, output.executors()[0])

        self.assertGreater(float(stats["max_drawdown"]), 0)

    def test_simpbot_processes_all_crossed_add_levels_on_gap_quote(self) -> None:
        path = write_config(
            """
[general]
name = "simpbot gap"
symbol = "BTCUSDT"
start = "smoke"
end = "smoke"
opp_executor = false

[signaler]
signal_kind = "manual"

[account]
name = "research"
starting_equity = 10000
maker_fee_pct = 0
taker_fee_pct = 0
slippage_pct = 0

[executor]
executor_kind = "simpbot"

[executor.pbot]
side = "long"
entry_price = 100
investment = 1000
risk_pct = 0.25
stop_loss_pct = 2
add_r_multiples = [1, 2, 3]
add_size_multipliers = [1, 1, 1]
trail_r_multiple = 0.5

[[events]]
kind = "signal"
ts = 1
side = "long"
signal_id = "gap"

[[events]]
kind = "quote"
ts = 2
bid = 100
ask = 100

[[events]]
kind = "quote"
ts = 3
bid = 106
ask = 106
""",
        )
        output = run_config(load_bot_config(path))
        executor = output.executors()[0]

        self.assertEqual(len([event for event in executor.events if event["kind"] == "pbot_add"]), 3)
        self.assertEqual(len(executor.ledger.positions), 4)

    def test_botmanager_direct_run_dispatches_to_simrunner(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config_path = root / "simgrid.toml"
            config_path.write_text(sim_grid_config(), encoding="utf-8")
            manager = BotManager(root / "grid.db", root)
            bot_id = manager.create(str(config_path))
            result = manager.run(bot_id, ["run", str(bot_id)])

            self.assertEqual(result["executors"][0]["name"], "simgridbot")

    def test_sweep_expansion_runs_family_executor_validation(self) -> None:
        raw = manual_sweep_raw()
        executor = raw["executor"]
        assert isinstance(executor, dict)
        grid = executor["grid"]
        assert isinstance(grid, dict)
        grid.pop("levels")
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(RuntimeError, "levels"):
                expand_sweep(99, raw, Path(tmp))


if __name__ == "__main__":
    unittest.main()
