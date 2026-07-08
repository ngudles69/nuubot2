import polars as pl

from nuubot.executors.trade.trade import TradeExecutor, TradeExecutorConfig
from nuubot.signalers.emacross.emacross import build_emacross_rows, check


def test_emacross_check_reads_previous_closed_bar() -> None:
    hourly = pl.DataFrame(
        {
            "open_time_us": [0, 1, 2, 3],
            "close_time_us": [0, 1, 2, 3],
            "event_ts_us": [1, 2, 3, 4],
            "open": [10.0, 9.0, 12.0, 13.0],
            "high": [10.5, 9.5, 12.5, 13.5],
            "low": [9.5, 8.5, 11.5, 12.5],
            "close": [10.0, 9.0, 12.0, 13.0],
            "volume": [1.0, 1.0, 1.0, 1.0],
        }
    )
    four_hour = pl.DataFrame(
        {
            "open_time_us": [0, 1, 2, 3],
            "close_time_us": [0, 1, 2, 3],
            "event_ts_us": [1, 2, 3, 4],
            "open": [1.0, 1.0, 1.0, 1.0],
            "high": [1.0, 1.0, 1.0, 1.0],
            "low": [1.0, 1.0, 1.0, 1.0],
            "close": [1.0, 1.0, 1.0, 1.0],
            "volume": [1.0, 1.0, 1.0, 1.0],
        }
    )

    rows = build_emacross_rows(hourly, four_hour, ema_fast=1, ema_slow=2, ema_regime=1, atr_period=1)
    signal = check(rows[2])

    assert rows[2]["signal"] == "long"
    assert signal == {
        "side": "long",
        "signal_id": rows[2]["signal_id"],
        "signal_ts_us": rows[2]["event_ts_us"],
        "atr_regime": rows[2]["atr_regime"],
    }
    assert check(rows[3]) is None


def test_emacross_cross_can_exist_without_regime_signal() -> None:
    hourly = pl.DataFrame(
        {
            "open_time_us": [0, 1, 2],
            "close_time_us": [0, 1, 2],
            "event_ts_us": [1, 2, 3],
            "open": [10.0, 9.0, 12.0],
            "high": [10.5, 9.5, 12.5],
            "low": [9.5, 8.5, 11.5],
            "close": [10.0, 9.0, 12.0],
            "volume": [1.0, 1.0, 1.0],
        }
    )
    four_hour = pl.DataFrame(
        {
            "open_time_us": [0, 1, 2],
            "close_time_us": [0, 1, 2],
            "event_ts_us": [1, 2, 3],
            "open": [100.0, 100.0, 100.0],
            "high": [100.0, 100.0, 100.0],
            "low": [100.0, 100.0, 100.0],
            "close": [100.0, 100.0, 100.0],
            "volume": [1.0, 1.0, 1.0],
        }
    )

    rows = build_emacross_rows(hourly, four_hour, ema_fast=1, ema_slow=2, ema_regime=1, atr_period=1)

    assert rows[2]["cross"] == "long"
    assert rows[2]["signal"] == ""
    assert check(rows[2]) is None


def test_trade_executor_uses_signal_from_previous_closed_bar_and_current_open() -> None:
    executor = TradeExecutor(TradeExecutorConfig(risk_pct=2.0))
    signal = {
        "side": "long",
        "entry_signal_id": "emacross:1:long",
        "signal_ts_us": 1,
        "atr_regime": 90.0,
    }

    assert executor.entry_plan(None, entry_price=10_000.0, cash=10_000.0) is None
    plan = executor.entry_plan(signal, entry_price=10_100.0, cash=10_000.0)

    assert plan is not None
    assert plan.entry_price == 10_100.0
    assert plan.notional == 200.0
    assert plan.tp_price == 10_190.0
    assert plan.sl_price == 10_070.0


if __name__ == "__main__":
    test_emacross_check_reads_previous_closed_bar()
    test_emacross_cross_can_exist_without_regime_signal()
    test_trade_executor_uses_signal_from_previous_closed_bar_and_current_open()
