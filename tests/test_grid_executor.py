from nuubot.executors.grid.grid import GridExecutor, GridExecutorConfig


def test_grid_executor_builds_bounds_levels_and_notional() -> None:
    plan = GridExecutor(GridExecutorConfig(investment=1000, upper_pct=5, lower_pct=3, levels=5)).start_plan("long", 100)

    assert plan.side == "long"
    assert round(plan.lower, 8) == 97
    assert round(plan.upper, 8) == 105
    assert tuple(round(level, 8) for level in plan.levels) == (97, 99, 101, 103, 105)
    assert plan.current_level == 1
    assert round(plan.per_level_notional, 8) == 333.33333333


def test_grid_executor_applies_reserve_pct() -> None:
    plan = GridExecutor(GridExecutorConfig(investment=1000, upper_pct=5, lower_pct=3, levels=5, reserve_pct=5)).start_plan("long", 100)

    assert round(plan.per_level_notional, 8) == 316.66666667


def test_grid_executor_rejects_bad_config() -> None:
    for config in (
        GridExecutorConfig(investment=0, upper_pct=5, lower_pct=3, levels=5),
        GridExecutorConfig(investment=1000, upper_pct=0, lower_pct=3, levels=5),
        GridExecutorConfig(investment=1000, upper_pct=5, lower_pct=0, levels=5),
        GridExecutorConfig(investment=1000, upper_pct=5, lower_pct=3, levels=2),
        GridExecutorConfig(investment=1000, upper_pct=5, lower_pct=3, levels=5, reserve_pct=-1),
        GridExecutorConfig(investment=1000, upper_pct=5, lower_pct=3, levels=5, reserve_pct=100),
    ):
        try:
            GridExecutor(config)
        except RuntimeError:
            pass
        else:
            raise AssertionError(f"accepted bad config: {config}")


def test_grid_executor_accepts_short_side() -> None:
    plan = GridExecutor(GridExecutorConfig(investment=1000, upper_pct=5, lower_pct=3, levels=5)).start_plan("short", 100)

    assert plan.side == "short"


def test_grid_executor_rejects_bad_side_and_price() -> None:
    executor = GridExecutor(GridExecutorConfig(investment=1000, upper_pct=5, lower_pct=3, levels=5))
    for side, price in (("flat", 100), ("long", 0)):
        try:
            executor.start_plan(side, price)
        except RuntimeError:
            pass
        else:
            raise AssertionError(f"accepted bad start plan: {side=} {price=}")


if __name__ == "__main__":
    test_grid_executor_builds_bounds_levels_and_notional()
    test_grid_executor_applies_reserve_pct()
    test_grid_executor_rejects_bad_config()
    test_grid_executor_accepts_short_side()
    test_grid_executor_rejects_bad_side_and_price()
