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
from research.gridsim.chart_items import bucket_index
from research.gridsim.config import BotConfig, Event, GridConfig, SignalerConfig, load_bot_config
from research.gridsim import daterange
from research.gridsim.data import kline_files, month_starts, parse_date_us, parse_end_us, timeframe_to_us
from research.gridsim.executors.grid import chart_display as grid_chart_display
from research.gridsim.report import config_table, signal_row, tradebot_level_table
from research.gridsim.runner import ManualGridRunner
from research.gridsim.signal_contract import payload_path_exists
from research.gridsim.signalers import momregime
from research.gridsim.signalers.manual import chart_display as manual_signaler_chart_display
from research.gridsim.sweep import SweepManager
from research.gridsim.sweeprun import SweeprunSpec


class GridSimTests(unittest.TestCase):
    def test_daterange_resolves_registry_and_calendar_names(self) -> None:
        self.assertIn("2022-Q2-BTC-BLACK-SWAN-BEAR", daterange.list())
        self.assertEqual(daterange.startend("BTC-2022-BLACK-SWAN-CRASH"), ("2022-04-01", "2022-06-30"))
        self.assertEqual(daterange.startend("2026-OUTSAMPLE-Q1"), ("2026-01-01", "2026-03-31"))
        self.assertEqual(daterange.startend("2026-OUTSAMPLE-H1"), ("2026-01-01", "2026-06-30"))

    def test_date_only_end_includes_the_whole_day(self) -> None:
        self.assertEqual(parse_end_us("2026-01-01"), parse_date_us("2026-01-02"))
        self.assertEqual(parse_end_us("2026-01-01T12:30:00"), parse_date_us("2026-01-01T12:30:00"))
        self.assertEqual([row.strftime("%Y-%m") for row in month_starts("2026-01-01", "2026-01-01")], ["2026-01"])
        self.assertEqual(
            [row.strftime("%Y-%m") for row in month_starts("2026-01-01", "2026-03-31")],
            ["2026-01", "2026-02", "2026-03"],
        )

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
        self.assertEqual((starts[0]["lower"], starts[0]["upper"]), (97.0, 105.0))
        self.assertEqual((starts[1]["lower"], starts[1]["upper"]), (95.0, 103.0))
        self.assertGreater(len(executors[1].ledger.fills), 0)

    def test_grid_atr_bounds_replace_fixed_pct_at_signal_start(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "grid_atr.toml"
            path.write_text(
                """
[general]
name = "grid atr smoke"
symbol = "BTCUSDT"
start = "smoke"
end = "smoke"
opp_executor = true

[signaler]
signal_kind = "manual"

[account]
name = "research"
starting_equity = 10000
maker_fee_pct = 0
taker_fee_pct = 0
slippage_pct = 0

[executor]
executor_kind = "grid"

[executor.grid]
side = "long"
entry_price = 100
investment = 1000
sigdir_pct = 5
oppdir_pct = 5
sigdir_atr_multiple = 1
oppdir_atr_multiple = 2
levels = 5
reserve_pct = 5

[[events]]
kind = "signal"
ts = 1
side = "long"
signal_id = "grid-long"
atr = 2

[[events]]
kind = "quote"
ts = 2
bid = 100
ask = 100
""".strip(),
                encoding="utf-8",
            )

            output = ManualGridRunner(load_bot_config(path)).run()
            starts = [next(event for event in row.events if event["kind"] == "executor_start") for row in output.executors()]

            self.assertEqual([row["side"] for row in starts], ["long", "short"])
            self.assertEqual([row["sigdir_atr_multiple"] for row in starts], [1.0, 1.0])
            self.assertEqual([row["oppdir_atr_multiple"] for row in starts], [2.0, 2.0])
            self.assertEqual([row["atr"] for row in starts], [2.0, 2.0])
            self.assertAlmostEqual(starts[0]["upper"], 102)
            self.assertAlmostEqual(starts[0]["lower"], 96)
            self.assertAlmostEqual(starts[1]["upper"], 104)
            self.assertAlmostEqual(starts[1]["lower"], 98)

    def test_grid_atr_bounds_skip_signal_until_atr_is_available(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "grid_atr_warmup.toml"
            path.write_text(
                """
[general]
name = "grid atr warmup"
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
executor_kind = "grid"

[executor.grid]
side = "long"
entry_price = 100
investment = 1000
sigdir_pct = 5
oppdir_pct = 5
sigdir_atr_multiple = 1
oppdir_atr_multiple = 2
levels = 5
reserve_pct = 5

[[events]]
kind = "signal"
ts = 1
side = "long"
signal_id = "grid-long"

[[events]]
kind = "quote"
ts = 2
bid = 100
ask = 100
""".strip(),
                encoding="utf-8",
            )

            output = ManualGridRunner(load_bot_config(path)).run()
            starts = [event for event in output.events if event["kind"] == "executor_start"]
            skips = [event for event in output.events if event["kind"] == "signal_skip"]

            self.assertEqual(starts, [])
            self.assertEqual(len(skips), 1)
            self.assertEqual(skips[0]["reason"], "missing_atr")

    def test_manual_signal_preserves_arbitrary_payload_fields(self) -> None:
        event = Event(
            "signal",
            1,
            side="long",
            signal_id="custom",
            atr=2,
            action="enter_long",
            payload={"regimes": {"ema250": {"state": "bull"}}, "custom_signal": "regime_ema250"},
        )

        row = signal_row(event)

        self.assertEqual(row["action"], "enter_long")
        self.assertEqual(row["atr"], 2.0)
        self.assertTrue(payload_path_exists(event.payload, "regimes.ema250.state"))
        self.assertEqual(row["payload"]["custom_signal"], "regime_ema250")

    def test_momregime_emits_structured_entry_payload(self) -> None:
        hour = 3_600_000
        events = tuple(Event("quote", index * hour, bid=100 + index, ask=100 + index) for index in range(8))
        config = BotConfig(
            name="momregime smoke",
            symbol="BTCUSDT",
            start="smoke",
            end="smoke",
            signaler=SignalerConfig("momregime", ema_fast=1, ema_slow=2, ema_regime=2),
            account=Account("research", 10000, 0, 0, 0, 1),
            grid=GridConfig("long", 100, 1000, 5, 5, 5, 5),
            events=events,
            raw={
                "signaler": {
                    "signal_kind": "momregime",
                    "momregime": {
                        "ema_fast": 1,
                        "ema_slow": 2,
                        "ema_regime": 2,
                        "interval_signal": "1h",
                        "interval_regime": "1h",
                        "momentum_lookback": 1,
                        "atr_period": 1,
                    },
                },
                "executor": {"executor_kind": "grid", "grid": {"side": "long", "entry_price": 100, "investment": 1000, "sigdir_pct": 5, "oppdir_pct": 5, "levels": 5, "reserve_pct": 5}},
            },
            opp_executor=False,
        )

        rows = momregime.calc_data(config, momregime.load_data(config))
        signals = [row for row in momregime.signals(rows) if row.action == "enter_long"]

        self.assertGreater(len(signals), 0)
        self.assertTrue(payload_path_exists(signals[0].payload, "regimes.trend.state"))
        self.assertTrue(payload_path_exists(signals[0].payload, "momentum.state"))
        self.assertGreater(signals[0].atr, 0)

    def test_pbot_cascades_after_winning_move_and_exits_profitably(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "pbot.toml"
            path.write_text(
                """
[general]
name = "pbot smoke"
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
executor_kind = "pbot"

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
signal_id = "pbot-long"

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
""".strip(),
                encoding="utf-8",
            )

            config = load_bot_config(path)
            output = ManualGridRunner(config).run()
            executor = output.executors()[0]

            self.assertIsNotNone(config.pbot)
            self.assertEqual(executor.name, "pbot")
            self.assertTrue(any(event["kind"] == "pbot_add" for event in executor.events))
            self.assertEqual(len(executor.ledger.positions), 2)
            self.assertTrue(all(position.status == "closed" for position in executor.ledger.positions.values()))
            self.assertGreaterEqual(round(executor.ledger.realized_pnl(), 8), 0)

    def test_pbot_trailing_stop_locks_more_after_price_extends(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "pbot_trail.toml"
            path.write_text(
                """
[general]
name = "pbot trail smoke"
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
executor_kind = "pbot"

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
signal_id = "pbot-long"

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
bid = 104
ask = 104

[[events]]
kind = "quote"
ts = 5
bid = 103
ask = 103
""".strip(),
                encoding="utf-8",
            )

            output = ManualGridRunner(load_bot_config(path)).run()
            executor = output.executors()[0]
            stop = next(event for event in executor.events if event["kind"] == "executor_stop")

            self.assertEqual(stop["reason"], "stop")
            self.assertAlmostEqual(float(stop["stop_price"]), 103)
            self.assertGreater(executor.ledger.realized_pnl(), 0)

    def test_pbot_post_add_stop_exits_at_modeled_stop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "pbot_stop.toml"
            path.write_text(
                """
[general]
name = "pbot stop smoke"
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
executor_kind = "pbot"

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
signal_id = "pbot-long"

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
bid = 100.5
ask = 100.5
""".strip(),
                encoding="utf-8",
            )

            output = ManualGridRunner(load_bot_config(path)).run()
            executor = output.executors()[0]
            stop = next(event for event in executor.events if event["kind"] == "executor_stop")
            stop_price = float(stop["stop_price"])
            exit_prices = [fill.price for fill in executor.ledger.fills if fill.ts == 4]

            self.assertEqual(stop["reason"], "stop")
            self.assertTrue(all(price == stop_price for price in exit_prices))
            self.assertGreaterEqual(round(executor.ledger.realized_pnl(), 8), 0)

    def test_pyramidbot_uses_atr_r_and_payload_requirements(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "pyramidbot.toml"
            path.write_text(
                """
[general]
name = "pyramidbot smoke"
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
executor_kind = "pyramidbot"

[executor.pyramidbot]
side = "long"
entry_price = 100
investment = 1000
risk_pct = 0.25
atr_multiple = 1
add_r_multiples = [1]
add_size_multipliers = [1]
lock_r_multiple = 0
trail_r_multiple = 0.5
required_payload_paths = ["regimes.ema250.state"]

[[events]]
kind = "signal"
ts = 1
side = "long"
signal_id = "pyramid-long"
atr = 2
payload = { regimes = { ema250 = { state = "bull" } } }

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
""".strip(),
                encoding="utf-8",
            )

            output = ManualGridRunner(load_bot_config(path)).run()
            executor = output.executors()[0]

            self.assertEqual(executor.name, "pyramidbot")
            self.assertTrue(any(event["kind"] == "pyramidbot_add" for event in executor.events))
            self.assertEqual(len(executor.ledger.positions), 2)
            self.assertTrue(all(position.status == "closed" for position in executor.ledger.positions.values()))
            self.assertGreaterEqual(round(executor.ledger.realized_pnl(), 8), 0)

    def test_tradebot_exits_at_atr_target(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tradebot_target.toml"
            path.write_text(
                """
[general]
name = "tradebot target smoke"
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
executor_kind = "tradebot"

[executor.tradebot]
side = "long"
entry_price = 100
investment = 1000
risk_pct = 1
atr_multiple = 1
reward_r_multiple = 2
stop_r_multiple = 1
trail_stop = false

[[events]]
kind = "signal"
ts = 1
side = "long"
signal_id = "trade-long"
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
""".strip(),
                encoding="utf-8",
            )

            output = ManualGridRunner(load_bot_config(path)).run()
            executor = output.executors()[0]
            stop = next(event for event in executor.events if event["kind"] == "executor_stop")

            self.assertEqual(executor.name, "tradebot")
            self.assertEqual(stop["reason"], "target")
            self.assertAlmostEqual(float(stop["target_price"]), 104)
            self.assertGreater(executor.ledger.realized_pnl(), 0)

    def test_tradebot_exits_at_atr_stop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tradebot_stop.toml"
            path.write_text(
                """
[general]
name = "tradebot stop smoke"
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
executor_kind = "tradebot"

[executor.tradebot]
side = "long"
entry_price = 100
investment = 1000
risk_pct = 1
atr_multiple = 1
reward_r_multiple = 2
stop_r_multiple = 1
trail_stop = false

[[events]]
kind = "signal"
ts = 1
side = "long"
signal_id = "trade-long"
atr = 2

[[events]]
kind = "quote"
ts = 2
bid = 100
ask = 100

[[events]]
kind = "quote"
ts = 3
bid = 98
ask = 98
""".strip(),
                encoding="utf-8",
            )

            output = ManualGridRunner(load_bot_config(path)).run()
            executor = output.executors()[0]
            stop = next(event for event in executor.events if event["kind"] == "executor_stop")

            self.assertEqual(stop["reason"], "stop")
            self.assertAlmostEqual(float(stop["stop_price"]), 98)
            self.assertLess(executor.ledger.realized_pnl(), 0)

    def test_trailing_tradebot_has_no_fixed_target_and_exits_at_trailing_stop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "trailing_tradebot.toml"
            path.write_text(
                """
[general]
name = "trailing tradebot smoke"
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
executor_kind = "trailing-tradebot"

[executor.tradebot]
side = "long"
entry_price = 100
investment = 1000
risk_pct = 1
atr_multiple = 1
reward_r_multiple = 3
stop_r_multiple = 1
trail_stop = false
trail_r_multiple = 2

[[events]]
kind = "signal"
ts = 1
side = "long"
signal_id = "trade-long"
atr = 2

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

[[events]]
kind = "quote"
ts = 4
bid = 104
ask = 104
""".strip(),
                encoding="utf-8",
            )

            output = ManualGridRunner(load_bot_config(path)).run()
            executor = output.executors()[0]
            start = next(event for event in executor.events if event["kind"] == "executor_start")
            stop = next(event for event in executor.events if event["kind"] == "executor_stop")

            self.assertEqual(executor.name, "trailing-tradebot")
            self.assertIsNone(start["target_price"])
            self.assertFalse(start["fixed_target"])
            self.assertTrue(start["trail_stop"])
            self.assertEqual(start["trail_r_multiple"], 1.0)
            self.assertEqual(stop["reason"], "stop")
            self.assertEqual(stop["ts"], 4)
            self.assertAlmostEqual(float(stop["stop_price"]), 104)
            self.assertGreater(executor.ledger.realized_pnl(), 0)
            self.assertIn("Trailing Stop", tradebot_level_table(output))
            self.assertNotIn("Target", tradebot_level_table(output))
            self.assertIn("Reward R Multiple", config_table(output))
            self.assertIn(">na</td>", config_table(output))

    def test_trailing_tradebot_short_trails_without_fixed_target(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "trailing_tradebot_short.toml"
            path.write_text(
                """
[general]
name = "trailing tradebot short smoke"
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
executor_kind = "trailing-tradebot"

[executor.tradebot]
side = "short"
entry_price = 100
investment = 1000
risk_pct = 1
atr_multiple = 1
reward_r_multiple = 3
stop_r_multiple = 1
trail_stop = false
trail_r_multiple = 2

[[events]]
kind = "signal"
ts = 1
side = "short"
signal_id = "trade-short"
atr = 2

[[events]]
kind = "quote"
ts = 2
bid = 100
ask = 100

[[events]]
kind = "quote"
ts = 3
bid = 94
ask = 94

[[events]]
kind = "quote"
ts = 4
bid = 96
ask = 96
""".strip(),
                encoding="utf-8",
            )

            output = ManualGridRunner(load_bot_config(path)).run()
            executor = output.executors()[0]
            start = next(event for event in executor.events if event["kind"] == "executor_start")
            stop = next(event for event in executor.events if event["kind"] == "executor_stop")

            self.assertEqual(executor.name, "trailing-tradebot")
            self.assertIsNone(start["target_price"])
            self.assertFalse(start["fixed_target"])
            self.assertTrue(start["trail_stop"])
            self.assertEqual(start["trail_r_multiple"], 1.0)
            self.assertEqual(stop["reason"], "stop")
            self.assertEqual(stop["ts"], 4)
            self.assertAlmostEqual(float(stop["stop_price"]), 96)
            self.assertGreater(executor.ledger.realized_pnl(), 0)

    def test_chart_display_ownership_split(self) -> None:
        config = load_bot_config(Path("workspace/research/gridsim/templates/smoke_long_grid.toml"))
        output = ManualGridRunner(config).run()
        rows = quote_rows(output)
        quote_ts = [row["ts"] for row in rows]
        signaler_items = manual_signaler_chart_display(output.config, output.plan, quote_ts, output.signals, rows)
        executor_items = grid_chart_display(output, quote_ts)
        self.assertEqual(chart_display(output), [*signaler_items, *executor_items])
        self.assertTrue(any(item["kind"] == "marker" for item in signaler_items))
        self.assertTrue(any(item["kind"] == "box" for item in executor_items))
        self.assertTrue(any(item["kind"] == "line" for item in executor_items))

    def test_emacross_signal_uses_next_bar_and_later_quote(self) -> None:
        hour = 3_600_000
        events = (
            Event("quote", 0, bid=10.0, ask=10.0),
            Event("quote", hour, bid=10.0, ask=10.0),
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
            signaler=SignalerConfig("emacross", ema_fast=1, ema_slow=2),
            account=Account("research", 10000, 0.05, 0.05, 0.03, 1),
            grid=GridConfig("long", 10, 1000, 5, 5, 5, 5),
            events=events,
            raw={
                "signaler": {
                    "signal_kind": "emacross",
                    "emacross": {
                        "ema_fast": 1,
                        "ema_slow": 2,
                        "interval_signal": "1h",
                        "ema_regime": 200,
                        "interval_regime": "1h",
                    },
                },
                "risk": {"risk_kind": "research"},
                "executor": {
                    "executor_kind": "grid",
                    "grid": {
                        "side": "long",
                        "entry_price": 10,
                        "investment": 1000,
                        "sigdir_pct": 5,
                        "oppdir_pct": 5,
                        "levels": 5,
                        "reserve_pct": 5,
                    },
                    "trade": {"risk_pct": 2},
                },
            },
            opp_executor=True,
        )
        output = ManualGridRunner(config).run()
        starts = [next(row for row in executor.events if row["kind"] == "executor_start") for executor in output.executors()]
        payload = chart_payload(output)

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
        for bot in payload["bots"].values():
            line_names = {item["name"] for item in bot["chart_display"] if item["kind"] == "line"}
            marker_names = {item["name"] for item in bot["chart_display"] if item["kind"] == "marker"}
            self.assertIn("EMA 1", line_names)
            self.assertIn("EMA 2", line_names)
            self.assertIn("Bull Cross", marker_names)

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
            self.assertEqual(payload["config"]["executor"]["grid"]["sigdir_pct"], 5)
            self.assertEqual(payload["config"]["executor"]["grid"]["oppdir_pct"], 3)
            self.assertNotIn("upper_pct", payload["config"]["executor"]["grid"])
            self.assertNotIn("lower_pct", payload["config"]["executor"]["grid"])
            self.assertIn("chart_display", payload)
            self.assertEqual(payload["stats"]["botruns"], 2)
            self.assertIn("net_profit_pct", payload["stats"])
            self.assertIn("apr_pct", payload["stats"])
            self.assertIn("max_drawdown", payload["stats"])
            self.assertIn("max_drawdown_pct", payload["stats"])
            self.assertEqual(payload["stats"]["wins"] + payload["stats"]["losses"] + payload["stats"]["flats"], 2)
            self.assertEqual(len(payload["botruns"]), 2)
            self.assertIn("investment", payload["botruns"][0])
            self.assertIn("duration_seconds", payload["botruns"][0])
            self.assertIn("net_profit_pct", payload["botruns"][0])
            self.assertIn("apr_pct", payload["botruns"][0])
            self.assertEqual([row["stats"]["botruns"] for row in payload["executors"]], [1, 1])
            self.assertEqual([panel["name"] for panel in payload["chart"]["panels"]], ["gridbot", "bot2"])
            self.assertEqual([panel["title"] for panel in payload["chart"]["panels"]], ["Executor 1", "Executor 2"])
            self.assertEqual(payload["chart"]["default_timeframe"], "1h")
            self.assertEqual([row["id"] for row in payload["chart"]["timeframes"]], ["15m", "1h", "4h", "1d"])
            self.assertEqual(set(payload["chart"]["views"]), {"15m", "1h", "4h", "1d"})
            self.assertEqual(len(payload["chart"]["volumes"]), len(payload["chart"]["ohlcv"]))
            for view in payload["chart"]["views"].values():
                self.assertEqual(len(view["volumes"]), len(view["ohlcv"]))
                self.assertEqual(len(view["bots"]["gridbot"]["balance"]), len(view["ohlcv"]))
                self.assertEqual(len(view["bots"]["gridbot"]["equity"]), len(view["ohlcv"]))
                self.assertEqual(len(view["bots"]["bot2"]["balance"]), len(view["ohlcv"]))
                self.assertEqual(len(view["bots"]["bot2"]["equity"]), len(view["ohlcv"]))
            self.assertEqual(len(payload["chart"]["bots"]["gridbot"]["balance"]), len(payload["chart"]["ohlcv"]))
            self.assertEqual(len(payload["chart"]["bots"]["gridbot"]["equity"]), len(payload["chart"]["ohlcv"]))
            self.assertEqual(len(payload["chart"]["bots"]["bot2"]["balance"]), len(payload["chart"]["ohlcv"]))
            self.assertEqual(len(payload["chart"]["bots"]["bot2"]["equity"]), len(payload["chart"]["ohlcv"]))
            self.assertGreater(len(payload["chart"]["bots"]["bot2"]["chart_display"]), 0)
            self.assertIn("Long Signal", {item["name"] for item in payload["chart"]["bots"]["bot2"]["chart_display"]})
            bot2_box_styles = {item["style_name"] for item in payload["chart"]["bots"]["bot2"]["chart_display"] if item["kind"] == "box"}
            self.assertEqual(bot2_box_styles, {"profit"})
            bot2_labels = {row["text"] for item in payload["chart"]["bots"]["bot2"]["chart_display"] if item["kind"] == "label" for row in item["data"]}
            self.assertTrue(any(label.startswith("#1 Short ") and (" +" in label or " -" in label) and " (" in label and ") [" in label for label in bot2_labels))
            bot2_label_classes = {row["pnl_class"] for item in payload["chart"]["bots"]["bot2"]["chart_display"] if item["kind"] == "label" for row in item["data"]}
            self.assertEqual(bot2_label_classes, {"positive"})
            bot2_label_rows = [row for item in payload["chart"]["bots"]["bot2"]["chart_display"] if item["kind"] == "label" for row in item["data"]]
            self.assertTrue(all("net_profit_text" in row and "apr_text" in row for row in bot2_label_rows))
            self.assertGreater(len(payload["chart"]["bots"]["bot2"]["fills"]), 0)
            self.assertLess(payload["chart"]["price_axis"]["min"], payload["chart"]["price_axis"]["max"])
            self.assertGreater(len(payload["chart"]["bots"]["gridbot"]["chart_display"]), 0)
            self.assertIn("Long Signal", {item["name"] for item in payload["chart"]["bots"]["gridbot"]["chart_display"]})
            gridbot_box_styles = {item["style_name"] for item in payload["chart"]["bots"]["gridbot"]["chart_display"] if item["kind"] == "box"}
            self.assertEqual(gridbot_box_styles, {"loss"})
            gridbot_labels = {row["text"] for item in payload["chart"]["bots"]["gridbot"]["chart_display"] if item["kind"] == "label" for row in item["data"]}
            self.assertTrue(any(label.startswith("#1 Long ") and (" +" in label or " -" in label) and " (" in label and ") [" in label for label in gridbot_labels))
            gridbot_label_classes = {row["pnl_class"] for item in payload["chart"]["bots"]["gridbot"]["chart_display"] if item["kind"] == "label" for row in item["data"]}
            self.assertEqual(gridbot_label_classes, {"negative"})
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
            self.assertIn("Net Profit %", report)
            self.assertIn("APR", report)
            self.assertIn("APR %", report)
            self.assertIn("(Net Profit%) [APR %]", report)
            self.assertIn("Expand All", report)
            self.assertIn("Collapse All", report)
            self.assertIn("Equity", report)
            self.assertIn("Balance", report)
            self.assertIn("balanceColor", report)
            self.assertIn("equityColor", report)
            self.assertIn('id="chart-tabs"', report)
            self.assertIn("chartRoot.views", report)
            self.assertNotIn("last < start", report)
            self.assertIn("Volume", report)
            self.assertIn("Bull cross", report)
            self.assertIn("xSymbol", report)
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
            self.assertIn('<th class="num" data-sort="1">Net Profit %</th>', report)
            self.assertIn('<th class="num" data-sort="1">APR %</th>', report)
            self.assertIn("Configuration", report)
            self.assertIn("Signal Direction %", report)
            self.assertIn("Opposite Direction %", report)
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

    def test_opp_executor_defaults_false(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "config.toml"
            text = Path("workspace/research/gridsim/templates/smoke_long_grid.toml").read_text(encoding="utf-8")
            path.write_text(text.replace("opp_executor = true\n", ""), encoding="utf-8")
            config = load_bot_config(path)
            output = ManualGridRunner(config).run()
            payload = chart_payload(output)

            self.assertFalse(config.opp_executor)
            self.assertEqual([row.title for row in output.executors()], ["Executor 1"])
            self.assertEqual([panel["title"] for panel in payload["panels"]], ["Executor 1"])
            self.assertNotIn("bot2", payload["bots"])

            manager = BotManager(root / "workspace/research/gridsim/gridsim.db", root / "workspace/research/gridsim")
            bot_id = manager.create(str(path))
            result = manager.run(bot_id, ["run", str(bot_id)])
            run_payload = json.loads((Path(result["run_dir"]) / "bot_1.json").read_text(encoding="utf-8"))
            self.assertEqual(len(run_payload["executors"]), 1)
            self.assertEqual([panel["title"] for panel in run_payload["chart"]["panels"]], ["Executor 1"])
            with closing(manager.connect()) as con:
                self.assertEqual(con.execute("select count(*) from ledgers").fetchone()[0], 1)

    def test_report_handles_many_grid_levels(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "levels_41.toml"
            text = Path("workspace/research/gridsim/templates/smoke_long_grid.toml").read_text(encoding="utf-8")
            path.write_text(text.replace("levels = 5", "levels = 41"), encoding="utf-8")
            manager = BotManager(root / "workspace/research/gridsim/gridsim.db", root / "workspace/research/gridsim")
            bot_id = manager.create(str(path))
            result = manager.run(bot_id, ["run", str(bot_id)])
            payload = json.loads((Path(result["run_dir"]) / "bot_1.json").read_text(encoding="utf-8"))

            self.assertEqual(payload["config"]["executor"]["grid"]["levels"], 41)
            self.assertEqual(manager.get(bot_id)["status"], "complete")
            self.assertTrue((Path(result["run_dir"]) / "bot_1.html").exists())

    def test_opp_executor_must_be_boolean(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.toml"
            text = Path("workspace/research/gridsim/templates/smoke_long_grid.toml").read_text(encoding="utf-8")
            path.write_text(text.replace("opp_executor = true", 'opp_executor = "true"'), encoding="utf-8")

            with self.assertRaisesRegex(RuntimeError, "opp_executor must be true or false"):
                load_bot_config(path)

    def test_chart_payload_uses_one_price_axis_for_panels(self) -> None:
        config = load_bot_config(Path("workspace/research/gridsim/templates/smoke_long_grid.toml"))
        payload = chart_payload(ManualGridRunner(config).run())
        self.assertEqual(len(payload["panels"]), 2)
        self.assertEqual([panel["title"] for panel in payload["panels"]], ["Executor 1", "Executor 2"])
        self.assertEqual(len(payload["bots"]["gridbot"]["balance"]), len(payload["ohlcv"]))
        self.assertEqual(len(payload["bots"]["gridbot"]["equity"]), len(payload["ohlcv"]))
        self.assertEqual(len(payload["bots"]["bot2"]["balance"]), len(payload["ohlcv"]))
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

    def test_bucket_index_uses_containing_candle(self) -> None:
        hour = 3_600_000
        buckets = [0, hour, 2 * hour]

        self.assertEqual(bucket_index(buckets, 0), 0)
        self.assertEqual(bucket_index(buckets, hour + 123), 1)
        self.assertEqual(bucket_index(buckets, 3 * hour), 2)

    def test_kline_files_can_require_complete_signal_window(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            jan = folder / "BTCUSDT-1h-2025-01.parquet"
            feb = folder / "BTCUSDT-1h-2025-02.parquet"
            jan.touch()

            with self.assertRaisesRegex(FileNotFoundError, "2025-02"):
                kline_files(folder, "BTCUSDT", "2025-01-01", "2025-02-28", "1h", require_complete=True)

            feb.touch()
            files = kline_files(folder, "BTCUSDT", "2025-01-01", "2025-02-28", "1h", require_complete=True)
            self.assertEqual([path.name for path in files], [jan.name, feb.name])

    def test_timeframe_lookup_supports_common_exchange_intervals(self) -> None:
        self.assertEqual(timeframe_to_us("15m"), 900_000_000)
        self.assertEqual(timeframe_to_us("1h"), 3_600_000_000)
        self.assertEqual(timeframe_to_us("1d"), 86_400_000_000)
        self.assertEqual(timeframe_to_us("1w"), 604_800_000_000)
        with self.assertRaisesRegex(ValueError, "unsupported timeframe: 1M"):
            timeframe_to_us("1M")

    def test_emacross_signaler_interval_is_configured(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.toml"
            path.write_text(
                """
[general]
name = "interval smoke"
symbol = "BTCUSDT"
start = "smoke"
end = "smoke"

[signaler]
signal_kind = "emacross"

[signaler.emacross]
ema_fast = 9
ema_slow = 21
interval_signal = "15m"
ema_regime = 200
interval_regime = "4h"

[account]
name = "research"
starting_equity = 10000
maker_fee_pct = 0.05
taker_fee_pct = 0.05

[executor]
executor_kind = "grid"

[executor.grid]
side = "long"
entry_price = 100
investment = 1000
sigdir_pct = 5
oppdir_pct = 3
levels = 5

[[events]]
kind = "quote"
ts = 1
bid = 100
ask = 100
""".strip(),
                encoding="utf-8",
            )

            self.assertEqual(load_bot_config(path).signaler.interval_signal, "15m")

    def test_emacross_signaler_rejects_old_parameter_names(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.toml"
            path.write_text(
                """
[general]
name = "old signaler"
symbol = "BTCUSDT"
start = "smoke"
end = "smoke"

[signaler]
signal_kind = "emacross"
fast = 9

[account]
name = "research"
starting_equity = 10000
maker_fee_pct = 0.05
taker_fee_pct = 0.05

[executor]
executor_kind = "grid"

[executor.grid]
side = "long"
entry_price = 100
investment = 1000
sigdir_pct = 5
oppdir_pct = 3
levels = 5

[[events]]
kind = "quote"
ts = 1
bid = 100
ask = 100
""".strip(),
                encoding="utf-8",
            )

            with self.assertRaisesRegex(RuntimeError, "missing \\[signaler\\.emacross\\]"):
                ManualGridRunner(load_bot_config(path)).run()

    def test_chart_validation_rejects_impossible_ohlc(self) -> None:
        rows = [{"time": "t1", "open": 100.0, "high": 101.0, "low": 0.00000001, "close": 100.5}]
        quotes = [Event("quote", 1, bid=99.0, ask=101.0)]

        with self.assertRaisesRegex(RuntimeError, "outside source quote range"):
            validate_ohlc_rows(rows, quotes)

    def test_sweep_summary_reads_fixed_result_tables(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run_dir = root / "sweepruns/sr_1_1"
            run_dir.mkdir(parents=True)
            config_path = run_dir / "sr_1_1.config.toml"
            config_path.write_text(
                """
[general]
name = "summary smoke"
symbol = "BTCUSDT"
start = "2025-01-01"
end = "2025-03-31"
opp_executor = true

[signaler]
signal_kind = "emacross"

[signaler.emacross]
ema_fast = 9
ema_slow = 21
interval_signal = "1h"
ema_regime = 200
interval_regime = "4h"

[executor]
executor_kind = "grid"

[executor.grid]
side = "long"
entry_price = 100
investment = 2000
sigdir_pct = 5
oppdir_pct = 10
levels = 11
reserve_pct = 5
""".strip(),
                encoding="utf-8",
            )
            manager = SweepManager(root / "sweeps.db", root / "sweeps", root / "sweepruns")
            manager.init_db()
            result = {
                "status": "complete",
                "timing_seconds": 1.25,
                "stats": {"botruns": 2, "wins": 1, "losses": 1, "net_pnl": 10.0, "apr_pct": 4.0, "max_drawdown": 3.0, "max_drawdown_pct": 0.03},
                "executors": [
                    {"index": 1, "title": "Executor 1", "stats": {"botruns": 1, "wins": 1, "losses": 0, "net_pnl": 25.0, "apr_pct": 10.0, "max_drawdown": 0.0}},
                    {"index": 2, "title": "Executor 2", "stats": {"botruns": 1, "wins": 0, "losses": 1, "net_pnl": -15.0, "apr_pct": -6.0}},
                ],
            }
            with closing(manager.connect()) as con:
                con.execute(
                    """
                    insert into sweep (sweep_id, config_path, doc, status, generated_count, created_at, updated_at)
                    values (1, ?, 'summary smoke', 'complete', 1, 'now', 'now')
                    """,
                    (str(root / "sweeps/s1.config.toml"),),
                )
                con.execute(
                    """
                    insert into sweeprun (
                      sweep_id, run_no, run_id, status, config_path, run_dir, db_path,
                      date_range_name, date_range_start, date_range_end, result_json, created_at
                    )
                    values (1, 1, 'sr_1_1', 'generated', ?, ?, ?, '2025-Q1', '2025-01-01', '2025-03-31', '{}', 'now')
                    """,
                    (str(config_path), str(run_dir), str(run_dir / "sr_1_1.db")),
                )
                con.commit()
            manager.finish_sweeprun(SweeprunSpec(1, 1, "sr_1_1", config_path, run_dir, run_dir / "sr_1_1.db"), result)

            combined = manager.summary(1)
            self.assertEqual(combined[0]["metric_scope"], "combined")
            self.assertEqual(combined[0]["date_range_name"], "2025-Q1")
            self.assertEqual(combined[0]["symbol"], "BTCUSDT")
            self.assertEqual(combined[0]["start"], "2025-01-01")
            signaler_config = json.loads(combined[0]["signaler_config_json"])
            self.assertEqual(signaler_config["emacross"]["ema_fast"], 9)
            self.assertEqual(signaler_config["emacross"]["ema_regime"], 200)
            self.assertEqual(combined[0]["net_pnl"], 10.0)
            self.assertEqual(combined[0]["max_dd"], 3.0)
            self.assertEqual(combined[0]["timing_seconds"], 1.25)

            executor = manager.summary(1, executor=1)
            self.assertEqual(executor[0]["metric_scope"], "Executor 1")
            self.assertEqual(executor[0]["datename"], "2025-Q1")
            self.assertEqual(executor[0]["executor_id"], 1)
            self.assertEqual(executor[0]["botruns"], 1)
            self.assertEqual(executor[0]["net_pnl"], 25.0)
            self.assertEqual(executor[0]["max_dd"], 0.0)

            with closing(manager.connect()) as con:
                row = con.execute(
                    """
                    select run_id, executor_index, date_range_name, executor_kind, net_pnl, max_dd
                    from sweeprun_executor_result
                    where sweep_id = 1 and executor_index = 1
                    """
                ).fetchone()
            self.assertEqual(tuple(row), ("sr_1_1", 1, "2025-Q1", "grid", 25.0, 0.0))


if __name__ == "__main__":
    unittest.main()
