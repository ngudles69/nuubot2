# Charts

Charts are organized as an always-on baseline plus composed display items.

## Baseline

The chart owns and always draws the baseline:

- OHLCV rows.
- candlesticks.
- volume.
- axes.
- crosshair.
- readout.
- shared primitive drawing code.

Baseline data does not belong to a signaler, executor, or risk module.

## Component Display

Signalers, executors, and risk modules may add chart items. They do not draw
directly. They return the values needed to draw display items. The chart draws
those items with shared primitive functions.

Backend composition:

```text
chart_items = []
chart_items += signaler.chart_display
chart_items += executor.chart_display
chart_items += risk.chart_display
```

Frontend draw flow:

```text
draw baseline

for item in chart_items:
    draw primitive item
```

The frontend may receive names or metadata, but it does not need to care whether
an item came from a signaler, executor, or risk module. It only cares about the
primitive `kind` and the values needed to draw it.

`risk.chart_display` is not built yet, but it will be composed into the same
flat list.

## Stages

Chart rendering has these stages:

1. Draw baseline.
2. Ask the signaler for `signaler.chart_display`.
3. Ask the executor for `executor.chart_display`.
4. Later, ask risk for `risk.chart_display`.
5. Compose those lists into one frontend-facing `chart_display`.
6. Frontend draws every item in that list.

The stage ownership matters even if the frontend receives one flat list.

## Chart Definition

The backend prepares the chart definition:

- baseline data.
- a flat `chart_display` list for the selected bot/report.

The frontend HTML reads that definition and draws it.

## Item Shape

`kind` is the primitive kind the chart renderer knows how to draw.

Current primitive kinds:

- `line`
- `marker`
- `box`

Examples:

```python
{"kind": "line", "name": "EMA 9", "data": [...], "style_name": "ema9"}
{"kind": "marker", "name": "Bull Signal", "data": [...], "style_name": "bull_signal"}
{"kind": "box", "name": "Grid Bounds", "points": [...], "style_name": "long"}
```

Domain meaning belongs in `name`, `style_name`, and the component that emitted
the item. Do not use primitive `kind` for domain concepts such as grid, hedge,
tradebot, crossover, or stop loss.

Components may include style hints or values such as `style_name` and later
color hints. The chart decides whether to use, override, or ignore them based on
chart config.

`name` should be kept. It is useful for legends, tooltips, debugging, and later
show/hide toggles when a chart gets too busy.

## Ownership

- Chart owns drawing primitives and baseline rendering.
- Signaler owns signaler display items such as EMA lines and raw crossover
  markers.
- Executor owns executor display items such as accepted signal arrows, entries,
  exits, grid boxes, and level lines.
- Risk will own risk display items such as risk boundaries, halted regions, or
  drawdown markers.

For EMA cross:

- raw EMA 9 / EMA 21 crossover dots are signaler display items.
- executor-accepted signal arrows are executor display items.

## Config

Display config will be layered in later. Chart settings own shared colors,
symbols, sizes, dash behavior, show/hide toggles, and override policy.

Current shared defaults live in `nuubot.core.chart_settings`. Reports should
reuse those defaults instead of carrying separate candle, volume, signal, fill,
overlay, or equity colors. The default candle style is `mt5-outline`.

## X-Axis Labels

Use TradingView-style contextual time labels. Each bar gets a deterministic
context label, then the chart library handles which labels are visible.

Label precedence:

1. new year: year, for example `2026`;
2. new month: month, for example `Mar`;
3. new day, when timeframe is not greater than 1d: day number, for example
   `14`;
4. new 4h boundary, when timeframe is not greater than 4h: time, for example
   `12:00`;
5. new hour, when timeframe is not greater than 1h: time, for example `13:00`;
6. otherwise: `HH:mm`.

For a 1h chart:

- the smallest meaningful label is the hour, for example `03:00`;
- day boundaries show the day number, for example `14`;
- month boundaries show the month, for example `Mar`;
- year boundaries show the year;
- full timestamps belong in the tooltip/readout, not repeated on every axis
  label.

For lower timeframes, the smallest meaningful label follows the bar timeframe.
For example, a 5m chart may show labels such as `21:15`, `22:00`, `22:30`, or
`23:10` when spacing allows. The tooltip/readout still contains the actual full
date/time for the selected bar.

Do not repeat the same full date label across many candles. Full date/time
belongs in the tooltip/readout.
