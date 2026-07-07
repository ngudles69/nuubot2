from __future__ import annotations

from contextlib import closing
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nuubot.executors.grid.grid import GridExecutor, GridExecutorConfig

from research.gridsim.account import Account
from research.gridsim.botmanager import BotManager
from research.gridsim.chart import aggregate_rows, chart_display, chart_payload, quote_rows, validate_ohlc_rows
from research.gridsim.config import BotConfig, Event, GridConfig, SignalerConfig, load_bot_config
from research.gridsim.executors.grid import chart_display as grid_chart_display
from research.gridsim.runner import ManualGridRunner
from research.gridsim.signalers.manual import chart_display as manual_signaler_chart_display


class GridSimTests(unittest.TestCase):
    def test_grid_math(self) -> None:
        plan = GridExecutor(GridExecutorConfig(1000, 5, 3, 5, reserve_pct=5)).start_plan("long", 100)
        self.assertEqual(tuple(round(level, 8) for level in plan.levels), (97, 99, 101, 103, 105))
        self.assertEqual(plan.current_level, 1)
        self.assertAlmostEqual(plan.per_level_notional, 316.66666667)

    def test_account_rejects_overallocation(self) -> None:
        account = Account("test", 100, 0.05, 0.05)
        with self.assertRaises(RuntimeError):
            account.reserve(101)

    def test_runner_replaces_entry_after_grid_exit(self) -> None:
        config = load_bot_config(Path("workspace/research/gridsim/templates/smoke_long_grid.toml"))
        output = ManualGridRunner(config).run()
        sides = [fill.side for fill in output.ledger.fills if ":level:2:" in fill.position_id]
        self.assertEqual(sides, ["buy", "sell", "buy", "sell"])

    def test_runner_starts_second_executor_short_with_same_timing(self) -> None:
        config = load_bot_config(Path("workspace/research/gridsim/templates/smoke_long_grid.toml"))
        output = ManualGridRunner(config).run()
        executors = output.executors()
        starts = [next(event for event in row.events if event["kind"] == "executor_start") for row in executors]
        stops = [next(event for event in row.events if event["kind"] == "executor_stop") for row in executors]

        self.assertEqual([row.title for row in executors], ["Executor 1", "Executor 2"])
        self.assertEqual([row.plan.side for row in executors], ["long", "short"])
        self.assertEqual(starts[0]["ts"], starts[1]["ts"])
        self.assertEqual(stops[0]["ts"], stops[1]["ts"])
        self.assertGreater(len(executors[1].ledger.fills), 0)

    def test_chart_display_ownership_split(self) -> None:
        config = load_bot_config(Path("workspace/research/gridsim/templates/smoke_long_grid.toml"))
        output = ManualGridRunner(config).run()
        quote_ts = [row["ts"] for row in quote_rows(output)]
        signaler_items = manual_signaler_chart_display(output.config, output.plan, quote_ts, output.signals)
        executor_items = grid_chart_display(output, quote_ts)
        self.assertEqual(chart_display(output), [*signaler_items, *executor_items])
        self.assertTrue(any(item["kind"] == "marker" for item in signaler_items))
        self.assertTrue(any(item["kind"] == "box" for item in executor_items))
        self.assertTrue(any(item["kind"] == "line" for item in executor_items))

    def test_emacross_signal_uses_next_bar_and_later_quote(self) -> None:
        hour = 3_600_000
        events = (
            Event("quote", 0, bid=10.0, ask=10.0),
            Event("quote", hour, bid=9.0, ask=9.0),
            Event("quote", 2 * hour, bid=12.0, ask=12.0),
            Event("quote", 3 * hour, bid=12.0, ask=12.0),
            Event("quote", 3 * hour + 1000, bid=11.9, ask=12.1),
            Event("quote", 3 * hour + 2000, bid=12.0, ask=12.0),
        )
        config = BotConfig(
            name="emacross smoke",
            symbol="BTCUSDT",
            start="smoke",
            end="smoke",
            signaler=SignalerConfig("emacross", fast=1, slow=2),
            account=Account("research", 10000, 0.05, 0.05, 0.03, 1),
            grid=GridConfig("long", 10, 1000, 5, 5, 5, 5),
            events=events,
            raw={
                "signaler": {"signal_kind": "emacross"},
                "risk": {"risk_kind": "research"},
                "executor": {"executor_kind": "grid"},
            },
        )
        output = ManualGridRunner(config).run()
        starts = [next(row for row in executor.events if row["kind"] == "executor_start") for executor in output.executors()]

        self.assertEqual(output.signals[0].ts, 3 * hour)
        self.assertEqual(output.signals[0].crossover_bar_ts, 2 * hour)
        self.assertEqual(output.signals[0].signal_bar_ts, 3 * hour)
        self.assertEqual([row["ts"] for row in starts], [3 * hour + 1000, 3 * hour + 1000])
        self.assertEqual([row["side"] for row in starts], ["long", "short"])
        self.assertEqual([row["entry"] for row in starts], [12.1, 11.9])
        self.assertAlmostEqual(starts[0]["lower"], 11.495)
        self.assertAlmostEqual(starts[0]["upper"], 12.705)
        self.assertAlmostEqual(starts[1]["lower"], 11.305)
        self.assertAlmostEqual(starts[1]["upper"], 12.495)
        self.assertEqual(starts[0]["signal_id"], output.signals[0].signal_id)
        self.assertGreater(starts[0]["ts"], starts[0]["signal_ts"])

    def test_botmanager_create_and_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = root / "workspace/research/gridsim/gridsim.db"
            results = root / "workspace/research/gridsim"
            manager = BotManager(db, results)
            bot_id = manager.create("workspace/research/gridsim/templates/smoke_long_grid.toml")
            result = manager.run(bot_id, ["run", str(bot_id)])
            run_dir = Path(result["run_dir"])
            self.assertEqual(run_dir.name, "bot_1")
            report_path = run_dir / "bot_1.html"
            json_path = run_dir / "bot_1.json"
            config_path = run_dir / "config.toml"
            db_path = run_dir / "bot_1.db"
            self.assertEqual({path.name for path in run_dir.iterdir()}, {"bot_1.html", "bot_1.json", "config.toml", "bot_1.db"})
            self.assertTrue(report_path.exists())
            self.assertTrue(json_path.exists())
            self.assertTrue(config_path.exists())
            self.assertTrue(db_path.exists())
            payload = json.loads(json_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["report_file"], "bot_1.html")
            self.assertEqual(payload["json_file"], "bot_1.json")
            self.assertEqual(payload["config_file"], "config.toml")
            self.assertEqual(payload["db_file"], "bot_1.db")
            self.assertEqual(Path(manager.get(bot_id)["template_path"]), config_path)
            self.assertIn("chart_display", payload)
            self.assertEqual(payload["stats"]["botruns"], 2)
            self.assertEqual(payload["stats"]["wins"] + payload["stats"]["losses"] + payload["stats"]["flats"], 2)
            self.assertEqual(len(payload["botruns"]), 2)
            self.assertEqual([row["stats"]["botruns"] for row in payload["executors"]], [1, 1])
            self.assertEqual([panel["name"] for panel in payload["chart"]["panels"]], ["gridbot", "bot2"])
            self.assertEqual([panel["title"] for panel in payload["chart"]["panels"]], ["Executor 1", "Executor 2"])
            self.assertEqual(len(payload["chart"]["volumes"]), len(payload["chart"]["ohlcv"]))
            self.assertEqual(len(payload["chart"]["bots"]["gridbot"]["equity"]), len(payload["chart"]["ohlcv"]))
            self.assertEqual(len(payload["chart"]["bots"]["bot2"]["equity"]), len(payload["chart"]["ohlcv"]))
            self.assertGreater(len(payload["chart"]["bots"]["bot2"]["chart_display"]), 0)
            self.assertIn("Long Signal", {item["name"] for item in payload["chart"]["bots"]["bot2"]["chart_display"]})
            self.assertGreater(len(payload["chart"]["bots"]["bot2"]["fills"]), 0)
            self.assertLess(payload["chart"]["price_axis"]["min"], payload["chart"]["price_axis"]["max"])
            self.assertGreater(len(payload["chart"]["bots"]["gridbot"]["chart_display"]), 0)
            self.assertIn("Long Signal", {item["name"] for item in payload["chart"]["bots"]["gridbot"]["chart_display"]})
            report = report_path.read_text(encoding="utf-8")
            self.assertIn("echarts.min.js", report)
            self.assertIn('font: 300 13px "Segoe UI", Arial, sans-serif', report)
            self.assertIn("Report: #1 - Research Manual Gridbot BTCUSDT smoke to smoke", report)
            self.assertIn("Overall Summary", report)
            self.assertIn("Executor 1 Summary", report)
            self.assertIn("Executor 2 Summary", report)
            self.assertIn('<section class="summary-row">', report)
            self.assertIn('<div class="summary-title">Performance</div>', report)
            self.assertIn('<div class="summary-title">Drawdown</div>', report)
            self.assertIn("Expand All", report)
            self.assertIn("Collapse All", report)
            self.assertIn("Equity", report)
            self.assertIn("Volume", report)
            self.assertIn("priceHeight = 375", report)
            self.assertIn("Executor Table", report)
            self.assertIn("Executor 1", report)
            self.assertIn("Executor 2", report)
            self.assertIn('class="table-heading"><h2>Executor Table</h2><input class="table-filter"', report)
            self.assertIn('<th class="text" data-sort="1">Start</th>', report)
            self.assertIn('<th class="text" data-sort="1">Stop</th>', report)
            self.assertIn('<th class="num" data-sort="1">Botruns</th>', report)
            self.assertIn('<th class="num" data-sort="1">Starting Price</th>', report)
            self.assertIn("Botruns", report)
            self.assertIn("Configuration", report)
            self.assertIn("Grid Levels", report)
            self.assertIn("Boundary Loss", report)
            self.assertIn("Positions", report)
            self.assertIn("<h3>Orders</h3>", report)
            self.assertIn("<h3>Fills</h3>", report)
            self.assertIn("table-filter", report)
            self.assertIn("data-sort", report)
            self.assertRegex(report, r'<td class="num"><span class="negative">-\d+\.\d{2}</span></td>')
            self.assertIn('<th class="text" data-sort="1">Key</th>', report)
            self.assertIn('<th class="num" data-sort="1">Allocated Investment</th>', report)
            self.assertIn('<th class="num" data-sort="1">Sz</th>', report)
            self.assertIn('<th class="num" data-sort="1">Buy Price</th>', report)
            self.assertIn('<tr><td class="center">4</td><td class="num">na</td>', report)
            self.assertIn('<tr><td class="center">0</td><td class="num">na</td>', report)
            self.assertIn('xAxisIndex: "all"', report)
            self.assertIn("scale: true", report)
            self.assertNotIn("min: c.price_axis", report)
            self.assertNotIn("max: c.price_axis", report)
            self.assertIn("dataZoom", report)
            self.assertEqual(manager.get(bot_id)["status"], "complete")
            with closing(manager.connect()) as con:
                self.assertEqual(con.execute("select count(*) from ledgers").fetchone()[0], 2)
                self.assertGreater(con.execute("select count(*) from orders").fetchone()[0], 0)
                self.assertGreater(con.execute("select count(*) from fills").fetchone()[0], 0)
                self.assertGreater(con.execute("select count(*) from positions").fetchone()[0], 0)

    def test_chart_payload_uses_one_price_axis_for_panels(self) -> None:
        config = load_bot_config(Path("workspace/research/gridsim/templates/smoke_long_grid.toml"))
        payload = chart_payload(ManualGridRunner(config).run())
        self.assertEqual(len(payload["panels"]), 2)
        self.assertEqual([panel["title"] for panel in payload["panels"]], ["Executor 1", "Executor 2"])
        self.assertEqual(len(payload["bots"]["gridbot"]["equity"]), len(payload["ohlcv"]))
        self.assertEqual(len(payload["bots"]["bot2"]["equity"]), len(payload["ohlcv"]))
        self.assertGreater(len(payload["bots"]["bot2"]["fills"]), 0)
        self.assertLess(payload["price_axis"]["min"], 97)
        self.assertGreater(payload["price_axis"]["max"], 105)

    def test_chart_aggregation_keeps_ohlc_range(self) -> None:
        rows = [
            {"time": "t1", "ts": 1, "open": 100, "high": 101, "low": 99, "close": 100, "volume": 2, "bid": 100, "ask": 100},
            {"time": "t2", "ts": 2, "open": 100, "high": 106, "low": 98, "close": 105, "volume": 3, "bid": 105, "ask": 105},
        ]
        self.assertEqual(aggregate_rows(rows, 10)[0]["open"], 100)
        self.assertEqual(aggregate_rows(rows, 10)[0]["high"], 106)
        self.assertEqual(aggregate_rows(rows, 10)[0]["low"], 98)
        self.assertEqual(aggregate_rows(rows, 10)[0]["close"], 105)
        self.assertEqual(aggregate_rows(rows, 10)[0]["volume"], 5)

    def test_chart_validation_rejects_impossible_ohlc(self) -> None:
        rows = [{"time": "t1", "open": 100.0, "high": 101.0, "low": 0.00000001, "close": 100.5}]
        quotes = [Event("quote", 1, bid=99.0, ask=101.0)]

        with self.assertRaisesRegex(RuntimeError, "outside source quote range"):
            validate_ohlc_rows(rows, quotes)


if __name__ == "__main__":
    unittest.main()
