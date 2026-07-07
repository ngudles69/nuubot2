from nuubot.core.config import bot_display_name


def test_bot_display_name_uses_user_name() -> None:
    assert bot_display_name(" my bot ", "conservative", "emacross", "dca") == "my bot"


def test_bot_display_name_defaults_to_risk_signaler_executor() -> None:
    assert bot_display_name(None, "aggressive", "emacross", "gridhedge") == "aggressive ema cross gridhedge bot"


if __name__ == "__main__":
    test_bot_display_name_uses_user_name()
    test_bot_display_name_defaults_to_risk_signaler_executor()
