from __future__ import annotations

from dataclasses import dataclass

from ..config import Event


HOUR_MS = 3_600_000


@dataclass(frozen=True, slots=True)
class ClosedBar:
    open_ts: int
    close: float


def ema_cross_signals(events: tuple[Event, ...], fast: int, slow: int, bar_ms: int = HOUR_MS) -> tuple[Event, ...]:
    bars = closed_bars(events, bar_ms)
    if len(bars) <= slow:
        return ()
    fast_ema = ema_values([bar.close for bar in bars], fast)
    slow_ema = ema_values([bar.close for bar in bars], slow)
    signals: list[Event] = []
    for index, bar in enumerate(bars[1:], start=1):
        if index < slow:
            continue
        prev_diff = fast_ema[index - 1] - slow_ema[index - 1]
        diff = fast_ema[index] - slow_ema[index]
        side = ""
        if prev_diff <= 0 < diff:
            side = "long"
        elif prev_diff >= 0 > diff:
            side = "short"
        if not side:
            continue
        # The crossover bar is closed. The signal belongs to the next bar open.
        signal_ts = bar.open_ts + bar_ms
        signals.append(
            Event(
                "signal",
                signal_ts,
                bid=bar.close,
                ask=bar.close,
                side=side,
                signal_id=f"emacross:{signal_ts}:{side}",
                crossover_bar_ts=bar.open_ts,
                signal_bar_ts=signal_ts,
            )
        )
    return tuple(signals)


def closed_bars(events: tuple[Event, ...], bar_ms: int) -> tuple[ClosedBar, ...]:
    bars: dict[int, ClosedBar] = {}
    for event in sorted((row for row in events if row.kind == "quote"), key=lambda row: row.ts):
        open_ts = event.ts // bar_ms * bar_ms
        bars[open_ts] = ClosedBar(open_ts, (event.bid + event.ask) / 2)
    return tuple(bars[key] for key in sorted(bars))


def ema_values(values: list[float], span: int) -> list[float]:
    if span <= 0:
        raise RuntimeError("ema span must be > 0")
    if not values:
        return []
    alpha = 2 / (span + 1)
    current = values[0]
    output = [current]
    for value in values[1:]:
        current = value * alpha + current * (1 - alpha)
        output.append(current)
    return output
