from __future__ import annotations

from contextlib import closing
import json
from pathlib import Path
import tempfile
import unittest

from gridsim.account import Account
from gridsim.botmanager import BotManager
from gridsim.chart import aggregate_rows, chart_display, chart_payload, quote_rows
from gridsim.config import load_bot_config
from gridsim.executors.grid import chart_display as grid_chart_display
from gridsim.grid import GridConfig, build_grid
from gridsim.runner import ManualGridRunner
from gridsim.signalers.manual import chart_display as manual_signaler_chart_display


class GridSimTests(unittest.TestCase):
    def test_grid_math(self) -> None:
        plan = build_grid(GridConfig("long", 100, 1000, 5, 3, 5))
        self.assertEqual(tuple(round(level, 8) for level in plan.levels), (97, 99, 101, 103, 105))
        self.assertEqual(plan.current_level, 1)
        self.assertAlmostEqual(plan.per_level_notional, 333.33333333)

    def test_account_rejects_overallocation(self) -> None:
        account = Account("test", 100, 0.05, 0.05)
        with self.assertRaises(RuntimeError):
            account.reserve(101)

    def test_runner_replaces_entry_after_grid_exit(self) -> None:
        config = load_bot_config(Path("workspace/templates/btc_long_grid_demo.toml"))
        output = ManualGridRunner(config).run()
        sides = [fill.side for fill in output.ledger.fills if ":level:2:" in fill.position_id]
        self.assertEqual(sides, ["buy", "sell", "buy", "sell"])

    def test_chart_display_ownership_split(self) -> None:
        config = load_bot_config(Path("workspace/templates/btc_long_grid_demo.toml"))
        output = ManualGridRunner(config).run()
        quote_ts = [row["ts"] for row in quote_rows(output)]
        signaler_items = manual_signaler_chart_display(output.config, output.plan, quote_ts)
        executor_items = grid_chart_display(output, quote_ts)
        self.assertEqual(chart_display(output), [*signaler_items, *executor_items])
        self.assertTrue(any(item["kind"] == "marker" for item in signaler_items))
        self.assertTrue(any(item["kind"] == "box" for item in executor_items))
        self.assertTrue(any(item["kind"] == "line" for item in executor_items))

    def test_botmanager_create_and_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = root / "workspace/db/gridsim.db"
            results = root / "workspace/results"
            manager = BotManager(db, results)
            bot_id = manager.create("workspace/templates/btc_long_grid_demo.toml")
            result = manager.run(bot_id, ["run", str(bot_id)])
            run_dir = Path(result["run_dir"])
            self.assertTrue((run_dir / "result.json").exists())
            self.assertTrue((run_dir / "orders.jsonl").exists())
            self.assertTrue((run_dir / "fills.jsonl").exists())
            self.assertTrue((run_dir / "positions.jsonl").exists())
            report_path = run_dir / f"report_{run_dir.name}.html"
            self.assertEqual(list(run_dir.glob("report*.html")), [report_path])
            payload = json.loads((run_dir / "result.json").read_text(encoding="utf-8"))
            self.assertIn("chart_display", payload)
            self.assertEqual([panel["name"] for panel in payload["chart"]["panels"]], ["gridbot", "bot2"])
            self.assertLess(payload["chart"]["price_axis"]["min"], payload["chart"]["price_axis"]["max"])
            self.assertGreater(len(payload["chart"]["bots"]["gridbot"]["chart_display"]), 0)
            report = report_path.read_text(encoding="utf-8")
            self.assertIn("echarts.min.js", report)
            self.assertIn('font: 300 13px "Segoe UI", Arial, sans-serif', report)
            self.assertIn("Report: #1 - Research Manual Gridbot BTCUSDT demo to demo", report)
            self.assertIn("<h2>Summary</h2>", report)
            self.assertIn("<h2>Chart</h2>", report)
            self.assertIn("Expand All", report)
            self.assertIn("Collapse All", report)
            self.assertIn("Executor Table", report)
            self.assertIn("Configuration", report)
            self.assertIn("Grid Levels", report)
            self.assertIn("Boundary Loss", report)
            self.assertIn("Positions", report)
            self.assertIn("<h3>Orders</h3>", report)
            self.assertIn("<h3>Fills</h3>", report)
            self.assertIn("table-filter", report)
            self.assertIn("data-sort", report)
            self.assertIn('xAxisIndex: "all"', report)
            self.assertIn("min: c.price_axis", report)
            self.assertIn("max: c.price_axis", report)
            self.assertIn("dataZoom", report)
            self.assertEqual(manager.get(bot_id)["status"], "complete")
            with closing(manager.connect()) as con:
                self.assertEqual(con.execute("select count(*) from ledgers").fetchone()[0], 1)
                self.assertGreater(con.execute("select count(*) from orders").fetchone()[0], 0)
                self.assertGreater(con.execute("select count(*) from fills").fetchone()[0], 0)
                self.assertGreater(con.execute("select count(*) from positions").fetchone()[0], 0)

    def test_chart_payload_uses_one_price_axis_for_panels(self) -> None:
        config = load_bot_config(Path("workspace/templates/btc_long_grid_demo.toml"))
        payload = chart_payload(ManualGridRunner(config).run())
        self.assertEqual(len(payload["panels"]), 2)
        self.assertLess(payload["price_axis"]["min"], 97)
        self.assertGreater(payload["price_axis"]["max"], 105)

    def test_chart_aggregation_keeps_ohlc_range(self) -> None:
        rows = [
            {"time": "t1", "ts": 1, "open": 100, "high": 101, "low": 99, "close": 100, "volume": 0, "bid": 100, "ask": 100},
            {"time": "t2", "ts": 2, "open": 100, "high": 106, "low": 98, "close": 105, "volume": 0, "bid": 105, "ask": 105},
        ]
        self.assertEqual(aggregate_rows(rows, 10)[0]["open"], 100)
        self.assertEqual(aggregate_rows(rows, 10)[0]["high"], 106)
        self.assertEqual(aggregate_rows(rows, 10)[0]["low"], 98)
        self.assertEqual(aggregate_rows(rows, 10)[0]["close"], 105)


if __name__ == "__main__":
    unittest.main()
