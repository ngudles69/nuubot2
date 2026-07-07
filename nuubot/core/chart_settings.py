from __future__ import annotations

from typing import Any


DEFAULT_CANDLE_STYLE = "mt5-outline"
DEFAULT_CANDLE_COLOR = "#15803d"
DEFAULT_CHART_SETTINGS_VERSION = 1


def chart_settings(candle_style: str = DEFAULT_CANDLE_STYLE, candle_color: str = DEFAULT_CANDLE_COLOR) -> dict[str, Any]:
    if candle_style == "mt5-outline":
        candle = {
            "style": candle_style,
            "upColor": candle_color,
            "downColor": "transparent",
            "upBorderColor": candle_color,
            "downBorderColor": candle_color,
        }
    else:
        candle = {
            "style": candle_style,
            "upColor": "#22c55e",
            "downColor": "#ef4444",
            "upBorderColor": "#22c55e",
            "downBorderColor": "#ef4444",
        }
    return {
        "version": DEFAULT_CHART_SETTINGS_VERSION,
        "candles": candle,
        "signals": {
            "bullColor": "#22c55e",
            "bearColor": "#ef4444",
        },
        "fills": {
            "entryColor": "#9ca3af",
            "exitProfitColor": "#22c55e",
            "exitLossColor": "#ef4444",
        },
        "overlays": {
            "long": {
                "color": "#22c55e",
                "boxWidth": 1.4,
                "boxOpacity": 0.9,
                "lineWidth": 0.9,
                "lineOpacity": 0.42,
            },
            "short": {
                "color": "#ef4444",
                "boxWidth": 1.4,
                "boxOpacity": 0.9,
                "lineWidth": 0.9,
                "lineOpacity": 0.42,
            },
            "entry": {
                "color": "#cbd5e1",
                "boxWidth": 1.2,
                "boxOpacity": 0.7,
                "lineWidth": 1.1,
                "lineOpacity": 0.78,
            },
            "default": {
                "color": "#94a3b8",
                "boxWidth": 1.2,
                "boxOpacity": 0.75,
                "lineWidth": 0.8,
                "lineOpacity": 0.35,
            },
            "dash": "dashed",
        },
        "volume": {
            "upColor": "rgba(34,197,94,.48)",
            "downColor": "rgba(239,68,68,.48)",
        },
        "equity": {
            "aboveColor": "#22c55e",
            "belowColor": "#ef4444",
            "baselineColor": "rgba(148,163,184,.32)",
            "step": "end",
        },
        "indicators": {
            "ema9Color": "#f59e0b",
            "ema21Color": "#06b6d4",
            "ema200Color": "#a855f7",
        },
    }
