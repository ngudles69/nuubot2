from pathlib import Path
import tempfile

import nuubot.server.botmanager as botmanager_module
from nuubot.server.botmanager import BotManager


TEMPLATE = """
[general]
symbol = "BTCUSDT"
timeframe = "1h"
quotes = "1s"

[signaler]
signal_kind = "emacross"

[risk]
risk_kind = "conservative"

[executor]
executor_kind = "trade"

[backtest]
start = "2025-01-01"
end = "2025-03-31"
"""

GRID_TEMPLATE = """
[general]
symbol = "BTCUSDT"
timeframe = "1h"
quotes = "1s"

[signaler]
signal_kind = "emacross"

[risk]
risk_kind = "conservative"

[executor]
executor_kind = "grid"

[executor.grid]
investment = 1000
upper_pct = 5
lower_pct = 3
levels = 11

[backtest]
start = "2025-01-01"
end = "2025-03-31"
"""

BAD_GRID_TEMPLATE = """
[general]
symbol = "BTCUSDT"
timeframe = "1h"
quotes = "1s"

[signaler]
signal_kind = "emacross"

[risk]
risk_kind = "conservative"

[executor]
executor_kind = "grid"

[backtest]
start = "2025-01-01"
end = "2025-03-31"
"""


def test_create_bot_from_template_defaults_name_and_id() -> None:
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        template_dir = root / "templates"
        template_dir.mkdir()
        (template_dir / "btc_tradebot.toml").write_text(TEMPLATE, encoding="utf-8")

        manager = BotManager(root / "backtest.db", template_dir)
        bot_id = manager.create("btc_tradebot.toml")
        row = manager.get(bot_id)

        assert bot_id == 1
        assert row.name == "conservative ema cross trade bot"
        assert row.status == "configured"


def test_create_grid_bot_from_template_defaults_name() -> None:
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        template_dir = root / "templates"
        template_dir.mkdir()
        (template_dir / "btc_gridbot.toml").write_text(GRID_TEMPLATE, encoding="utf-8")

        manager = BotManager(root / "backtest.db", template_dir)
        bot_id = manager.create("btc_gridbot.toml")
        row = manager.get(bot_id)

        assert bot_id == 1
        assert row.name == "conservative ema cross grid bot"
        assert row.status == "configured"


def test_create_grid_bot_requires_grid_section() -> None:
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        template_dir = root / "templates"
        template_dir.mkdir()
        (template_dir / "bad_grid.toml").write_text(BAD_GRID_TEMPLATE, encoding="utf-8")

        manager = BotManager(root / "backtest.db", template_dir)
        try:
            manager.create("bad_grid.toml")
        except RuntimeError as exc:
            assert "missing [grid]" in str(exc)
        else:
            raise AssertionError("accepted grid template without [executor.grid]")


def test_run_grid_bot_passes_grid_config_and_quotes_to_proof_runner() -> None:
    calls = []

    class FakeTimer:
        values = {"total": 0.0}

    def fake_run_proof(config, executors):
        calls.append((config, executors))
        return Path("fake-run"), FakeTimer()

    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        template_dir = root / "templates"
        template_dir.mkdir()
        (template_dir / "btc_gridbot.toml").write_text(GRID_TEMPLATE, encoding="utf-8")

        original = botmanager_module.run_proof
        botmanager_module.run_proof = fake_run_proof
        try:
            manager = BotManager(root / "backtest.db", template_dir)
            bot_id = manager.create("btc_gridbot.toml")
            result = manager.run(bot_id)
        finally:
            botmanager_module.run_proof = original

    assert result["executor_kind"] == "grid"
    assert len(calls) == 1
    config, executors = calls[0]
    assert executors == ("grid",)
    assert config.quotes == "1s"
    assert config.executor_config == {
        "investment": 1000.0,
        "upper_pct": 5.0,
        "lower_pct": 3.0,
        "levels": 11,
    }


if __name__ == "__main__":
    test_create_bot_from_template_defaults_name_and_id()
    test_create_grid_bot_from_template_defaults_name()
    test_create_grid_bot_requires_grid_section()
    test_run_grid_bot_passes_grid_config_and_quotes_to_proof_runner()
