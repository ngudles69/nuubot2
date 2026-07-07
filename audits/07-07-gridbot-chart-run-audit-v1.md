# GridBot Chart Run Audit

Date: 2026-07-07

## Result

PASS after fixes.

## Fixes From Adversarial Audits

- Moved Nautilus quote root from `D:\workspace\data\nautilus\quotes` to canonical `C:\workspace\data\nautilus\quotes`.
- Re-ran bot 3 from the canonical quote catalog.
- Sorted exported orders, positions, and fills chronologically.
- Derived closed GridBot position side from `position_id` when Nautilus reports closed side as `flat`.
- Kept bot-level wins/losses as executor-run stats, and added `position_wins`, `position_losses`, and `position_win_rate`.
- Updated chart marker sizes: entry rings `9`, exit rings `19`.

## Latest Proof

- Run: `uv run python -m nuubot.botmanager run 3`
- Result dir: `workspace/results/bot_3_btcusdt_2025-01-01_2025-03-31`
- Quote root: `C:\workspace\data\nautilus\quotes`
- Stats: `positions=125`, `closed_positions=125`, `orders=316`, `fills=250`, `open=0`
- Bot-level: `bots=1`, `wins=1`, `losses=0`, `win_rate=100.0`
- Position-level: `position_wins=99`, `position_losses=26`, `position_win_rate=79.2`
- Net PnL: `65.45696629`

## Spot Checks

- Recomputed all 125 position PnLs from fills and commissions: max diff `0.0`.
- Random fill samples matched quote catalog bid/ask execution rules.
- Independent agents checked all fills against quote ticks and found `0` bid/ask violations.
- Playwright rendered `report_gridbot.html` and saved `ss/gridbot_chart_playwright.png`.

## Remaining Gap

TradeBot still uses the bar proof loop. Move it to the same quote-catalog execution path before comparing TradeBot and GridBot apples-to-apples.

## Bloat Check

No fake GridBot runner, duplicate exit path, or unused GridBot abstraction found. The remaining issue is the known TradeBot quote-loop gap.
