from nuubot.proof import CHART_RIGHT_PAD_BARS, chart_categories, executor_chart_display, lifecycle_botruns, report_file_plan, stats_row, summary_cards_html


def test_tradebot_stats_are_one_bot_per_closed_position() -> None:
    positions = [
        {"status": "closed", "total_pnl": 2.0, "side": "flat", "position_id": "p1"},
        {"status": "closed", "total_pnl": -1.0, "side": "flat", "position_id": "p2"},
    ]
    orders = [
        {"status": "canceled", "position_id": "p1", "tags_json": '["role:entry", "side:long"]'},
        {"status": "filled", "position_id": "p2", "tags_json": '["role:entry", "side:short"]'},
    ]
    stats = stats_row("tradebot", positions, orders, [])
    assert stats["bots"] == 2
    assert stats["botruns"] == 2
    assert stats["canceled_orders"] == 1
    assert stats["expected_value"] == 0.5
    assert stats["gross_profit"] == 2.0
    assert stats["gross_loss"] == 1.0
    assert stats["payoff_ratio"] == 2.0
    assert stats["wins"] == 1
    assert stats["losses"] == 1
    assert stats["win_rate"] == 50.0
    assert stats["loss_rate"] == 50.0
    assert stats["avg_pnl"] == 0.5
    assert stats["largest_pnl"] == 2.0
    assert stats["smallest_pnl"] == -1.0
    assert stats["avg_win"] == 2.0
    assert stats["largest_win"] == 2.0
    assert stats["smallest_win"] == 2.0
    assert stats["longest_win_streak"] == 1
    assert stats["avg_loss"] == -1.0
    assert stats["largest_loss"] == -1.0
    assert stats["smallest_loss"] == -1.0
    assert stats["longest_loss_streak"] == 1
    assert stats["profit_factor"] == 2.0
    assert stats["max_drawdown"] == 1.0
    assert stats["max_drawdown_pct"] == 0.01
    assert stats["total_drawdown"] == 1.0
    assert stats["avg_drawdown"] == 1.0
    assert stats["longest_drawdown_streak"] == 1
    assert stats["recovery_factor"] == 1.0
    assert stats["sharpe_per_bot"] == 0.33333333
    assert stats["sharpe_ratio"] == 0.33333333
    assert stats["long_count"] == 1
    assert stats["long_rate"] == 50.0
    assert stats["long_win_rate"] == 100.0
    assert stats["long_net_pnl"] == 2.0
    assert stats["long_max_drawdown"] == 0.0
    assert stats["short_count"] == 1
    assert stats["short_rate"] == 50.0
    assert stats["short_win_rate"] == 0.0
    assert stats["short_net_pnl"] == -1.0
    assert stats["short_max_drawdown"] == 1.0


def test_gridbot_stats_are_by_botrun_when_events_exist() -> None:
    positions = [
        {"status": "closed", "total_pnl": 2.0, "ts_opened": 10, "ts_closed": 20},
        {"status": "closed", "total_pnl": -1.0, "ts_opened": 30, "ts_closed": 40},
    ]
    botruns = [
        {"pnl": 2.0},
        {"pnl": -1.0},
    ]
    stats = stats_row("gridbot", positions, [], [], botruns)
    assert stats["bots"] == 2
    assert stats["botruns"] == 2
    assert stats["wins"] == 1
    assert stats["losses"] == 1
    assert stats["win_rate"] == 50.0
    assert stats["position_wins"] == 1
    assert stats["position_losses"] == 1
    assert stats["position_win_rate"] == 50.0


def test_summary_cards_use_current_report_labels() -> None:
    payload = {
        "config": {"symbol": "BTCUSDT", "start": "2025-01-01", "end": "2025-03-31"},
        "chart": {"ohlcv": [1, 2]},
        "stats": {
            "gridbot": {
                "botruns": 1,
                "closed_positions": 1,
                "positions": 1,
                "orders": 2,
                "fills": 1,
                "canceled_orders": 1,
                "wins": 1,
                "losses": 0,
                "flats": 0,
                "win_rate": 100.0,
                "loss_rate": 0.0,
                "net_pnl": 2.0,
                "net_pnl_pct": 0.02,
                "expected_value": 2.0,
                "gross_profit": 2.0,
                "gross_loss": 0.0,
                "profit_factor": None,
                "payoff_ratio": None,
                "max_drawdown": 0.0,
                "max_drawdown_pct": 0.0,
                "total_drawdown": 0.0,
                "avg_drawdown": 0.0,
                "longest_drawdown_streak": 0,
                "recovery_factor": None,
                "sharpe_ratio": 0.0,
                "avg_win": 2.0,
                "largest_win": 2.0,
                "smallest_win": 2.0,
                "longest_win_streak": 1,
                "avg_loss": 0.0,
                "largest_loss": 0.0,
                "smallest_loss": 0.0,
                "longest_loss_streak": 0,
                "long_count": 1,
                "long_rate": 100.0,
                "long_win_rate": 100.0,
                "long_net_pnl": 2.0,
                "long_avg": 2.0,
                "long_largest": 2.0,
                "long_smallest": 2.0,
                "long_max_drawdown": 0.0,
                "long_profit_factor": None,
                "long_sharpe_ratio": 0.0,
                "long_streak": 1,
                "short_count": 0,
                "short_rate": 0.0,
                "short_win_rate": 0.0,
                "short_net_pnl": 0.0,
                "short_avg": 0.0,
                "short_largest": 0.0,
                "short_smallest": 0.0,
                "short_max_drawdown": 0.0,
                "short_profit_factor": None,
                "short_sharpe_ratio": 0.0,
                "short_streak": 0,
            }
        },
    }

    html = summary_cards_html(payload, "gridbot")

    for label in ["Info", "Statistics", "Performance", "Cancellations", "Expected Value", "Gross Profit", "Sharpe Ratio", "Win/Loss", "Payoff Ratio", "Long", "Short", "Drawdown", "Total DD", "Average DD"]:
        assert label in html
    assert "Average Net Profit" not in html
    assert "Position Win Rate" not in html
    assert "Ratios" not in html
    assert "Win Rate" not in html


def test_lifecycle_botruns_consume_stop_events_in_order() -> None:
    events = [
        {"kind": "executor_start", "ts_event": 10, "side": "long"},
        {"kind": "executor_start", "ts_event": 20, "side": "long"},
        {"kind": "executor_stop", "ts_event": 30, "reason": "boundary"},
        {"kind": "executor_stop", "ts_event": 40, "reason": "boundary"},
    ]

    rows = lifecycle_botruns("gridbot", [], [], [], events)

    assert [row["ts_start"] for row in rows] == [10, 20]
    assert [row["ts_stop"] for row in rows] == [30, 40]


def test_single_bot_run_writes_one_report_file() -> None:
    assert report_file_plan({"bots": {"gridbot": {}}}) == [("report.html", "gridbot")]
    assert report_file_plan({"bots": {"gridbot": {}, "tradebot": {}}}) == [
        ("report_gridbot.html", "gridbot"),
        ("report_tradebot.html", "tradebot"),
        ("report.html", "gridbot"),
    ]


def test_chart_categories_reserve_empty_right_side() -> None:
    categories = chart_categories([
        {"open_time_us": 1_735_689_600_000_000},
        {"open_time_us": 1_735_693_200_000_000},
    ])
    assert len(categories) == 2 + CHART_RIGHT_PAD_BARS
    assert categories[1] == "2025-01-01 01:00"
    assert categories[2] == "2025-01-01 02:00"


def test_executor_chart_display_uses_primitive_kinds() -> None:
    bot = {
        "stats": {"bot": "gridbot"},
        "fills": [],
        "orders": [],
        "events": [
            {"kind": "executor_start", "ts_event": 1_735_689_601_000_000_000, "side": "long", "entry": 100.0},
            {"kind": "executor_stop", "ts_event": 1_735_689_602_000_000_000, "side": "long"},
        ],
    }

    items = executor_chart_display(bot, [1_735_689_600_000_000])
    signal = next(item for item in items if item["name"] == "Bull Signal")

    assert signal == {
        "kind": "marker",
        "name": "Bull Signal",
        "style_name": "bull_signal",
        "data": [
            {
                "name": "bull signal",
                "kind": "bull",
                "value": [0, 100.0],
                "reason": "executor_long",
                "time": "2025-01-01 00:00",
            }
        ],
    }


def test_chart_item_kind_is_primitive_not_domain() -> None:
    bot = {
        "stats": {"bot": "gridbot"},
        "fills": [],
        "orders": [],
        "events": [
            {
                "kind": "executor_start",
                "ts_event": 1_735_689_601_000_000_000,
                "side": "long",
                "entry": 100.0,
                "lower": 95.0,
                "upper": 105.0,
                "levels": [95.0, 100.0, 105.0],
            },
        ],
    }

    kinds = {item["kind"] for item in executor_chart_display(bot, [1_735_689_600_000_000])}

    assert "grid" not in kinds
    assert {"box", "line", "marker"} <= kinds


if __name__ == "__main__":
    test_tradebot_stats_are_one_bot_per_closed_position()
    test_gridbot_stats_are_by_botrun_when_events_exist()
    test_summary_cards_use_current_report_labels()
    test_lifecycle_botruns_consume_stop_events_in_order()
    test_single_bot_run_writes_one_report_file()
    test_chart_categories_reserve_empty_right_side()
    test_executor_chart_display_uses_primitive_kinds()
    test_chart_item_kind_is_primitive_not_domain()
