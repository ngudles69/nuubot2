from nuubot.proof import CHART_RIGHT_PAD_BARS, chart_categories, stats_row


def test_tradebot_stats_are_one_bot_per_closed_position() -> None:
    positions = [
        {"status": "closed", "total_pnl": 2.0},
        {"status": "closed", "total_pnl": -1.0},
    ]
    stats = stats_row("tradebot", positions, [], [])
    assert stats["bots"] == 2
    assert stats["wins"] == 1
    assert stats["losses"] == 1
    assert stats["win_rate"] == 50.0


def test_gridbot_stats_are_one_executor_bot() -> None:
    positions = [
        {"status": "closed", "total_pnl": 2.0},
        {"status": "closed", "total_pnl": -1.0},
    ]
    stats = stats_row("gridbot", positions, [], [])
    assert stats["bots"] == 1
    assert stats["wins"] == 1
    assert stats["losses"] == 0
    assert stats["win_rate"] == 100.0


def test_chart_categories_reserve_empty_right_side() -> None:
    categories = chart_categories([
        {"ts_us": 1_735_689_600_000_000},
        {"ts_us": 1_735_693_200_000_000},
    ])
    assert len(categories) == 2 + CHART_RIGHT_PAD_BARS
    assert categories[1] == "2025-01-01 01:00"
    assert categories[2] == "2025-01-01 02:00"


if __name__ == "__main__":
    test_tradebot_stats_are_one_bot_per_closed_position()
    test_gridbot_stats_are_one_executor_bot()
    test_chart_categories_reserve_empty_right_side()
