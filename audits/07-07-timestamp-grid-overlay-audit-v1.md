# Timestamp And Grid Overlay Audit

Status: PASS.

Read-only audit result:

- Candle identity/load path loads configured `1h` and separate `4h` candle
  Parquet.
- Candle data keeps `open_time_us`, `close_time_us`, and derived
  `event_ts_us`.
- Nautilus `Bar.ts_event` uses `event_ts_us`.
- Chart candle buckets use `open_time_us`.
- Signal markers use signal `event_ts_us` bucket.
- Transaction markers use fill timestamps bucketed to candle `open_time_us`.
- `scripts/Verifier.py` and `scripts/Compare-TradeBotNautilusQuoteFeeds.py`
  no longer aggregate `1s` data for signal candles.

Additional implementation proof:

- GridBot report regenerated at
  `workspace/results/bot_3_btcusdt_2025-01-01_2025-03-31/report_gridbot.html`.
- GridBot overlay payload has `18` boxes and `198` dashed level lines.
- GridBot lifecycle payload has `18` `executor_start` events and `18`
  `executor_stop` events; overlays are drawn from those events.
- TradeBot overlay payload has TP/SL boxes and entry lines.
- Playwright screenshot saved at `ss/gridbot_executor_lifecycle_overlay.png`.
