# HANDOFF-RESEARCH.md

Last updated: 2026-07-10

## Focus

- Worktree: `/home/pc/nuunuu/nuubot2`.
- Current lane: GridSim / grid-bot research.
- This handoff is the temporary quick-capture doc. Promote confirmed points to
  `AGENTS.md`, `wiki/project.md`, or focused wiki pages during a later cleanup
  pass.
- Keep GridSim research under `research/gridsim/**`,
  `wiki/research/gridsim/**`, and `workspace/research/gridsim/**`.
- Runtime manager DB: `workspace/research/gridsim/gridsim.db`.
- Root command: `./gridsim.sh`.

## Branch / Merge Context

- Current session is on `master`, but active work is GridSim / `pbot`
  research.
- Keep detailed research state in this file while leaving `HANDOFF.md` focused
  on the root Nautilus proof lane.
- Preserve the path back into the shared codebase: keep shared changes in
  `nuubot/**`, `scripts/**`, and durable wiki pages small, verified, and easy
  to migrate or merge back deliberately.

## Current Capture

- Latest change: added an extensible signaler/executor contract and a separate
  experimental `pyramidbot` family without changing the existing `pbot`
  parity executor.
  - Signalers declare `SIGNAL_LIST` plus field/payload capabilities; extras
    are arbitrary, not a fixed enum.
  - Executors declare required standard entry actions, fields such as `atr`,
    and optional dotted payload paths such as `momentum.state` or
    `regimes.hurst.state`.
  - `momregime` is the first structured research signaler and emits entry
    signals plus `regime_change` signals and nested `regimes.*` /
    `momentum.*` payload.
  - `pyramidbot`, `pyramidbot-hurst`, and `pyramidbot-momentum` are mapped as
    variants of the new `pyramidbot` family and read `[executor.pyramidbot]`.
  - Runtime missing requirements emit `signal_skip` rather than opening a
    botrun.
  - Durable docs updated in `wiki/research/gridsim/architecture.md` and
    `wiki/research/gridsim/index.md`.
  - Verified with `uv run python -m compileall research/gridsim tests` and
    `uv run python -m unittest tests.test_gridsim -v` (33 tests passing).
- Status: botrun failure-analysis extractor and review-column docs are
  implemented and verified.
- Captured today's context in this handoff before any durable wiki/AGENTS
  cleanup:
  - Sweep 1 quick-start facts and query;
  - defensive pyramid executor principles;
  - explicit rule that pyramid is not DCA and only cascades entries while
    winning;
  - no-modeled-loss-after-first-cascade invariant, with only unforeseen
    black-swan slippage/gap risk treated as an exception;
  - strategy principles are still temporary here; root `AGENTS.md` only has a
    routing pointer into the research workspace, and `wiki/project.md` has not
    yet been updated.

## Botrun Failure Analysis

- Focused botrun reports are generated with
  `uv run python -m research.gridsim.botrun_analysis <sweeprun_id> <botrun_index>`.
- Output lives under
  `workspace/research/gridsim/analysis/botruns/<sweeprun_id>/`.
- The extractor reuses the standard GridSim HTML/report renderer and trims the
  chart payload to one botrun plus context candles.
- Review annotations are stored on run-local `botruns` rows:
  `analysis_status`, `failure_category`, `failure_subcategory`,
  `failure_reason`, `failure_description`, `wrong_assumption`,
  `failure_tags_json`, `what_could_be_done`, `suggested_action`,
  `review_confidence`, `reviewed_at`, and `reviewed_by`.
- `positions.trade_failure_reason` mirrors the short botrun reason for quick
  table scanning, but botrun remains the primary analysis unit.
- Durable guidance now lives in
  `wiki/research/gridsim/botrun_analysis.md`.

## Adversarial Executor Audit Gaps

Captured on 2026-07-10 from four read-only adversarial agents covering grid,
`pbot`, `tradebot`, and shared accounting/reporting. No files were edited by
the agents. Treat this as a prioritized repair backlog before trusting more
executor comparisons or rerunning optimization sweeps.

### Critical / High

- Stop exits hide gap-through-stop losses.
  - Affected paths:
    - `research/gridsim/runner.py`: `manage_tradebot`, `manage_pbot`,
      `exit_tradebot`, `exit_pbot`.
    - `research/gridsim/ledger.py`: `Ledger.fill`.
  - Problem: `pbot` and `tradebot` detect stop crosses using executable
    bid/ask, but pass the configured `stop_price` into the market exit. If a
    long stop is `98` and next bid is `90`, the simulator exits near `98`, not
    `90`, understating loss, drawdown, and fees.
  - Desired behavior: stop-market exits should trigger on bid/ask cross and
    fill from the current executable quote side, with modeled slippage/fee
    applied there. This is especially important for trailed stops and gap
    scenarios.

- Reported equity-series drawdown is not executable bid/ask equity.
  - Affected paths:
    - `research/gridsim/report.py`: `equity_quote_rows`.
    - `research/gridsim/account_series.py`: `mark_to_market_pnl`.
    - `research/gridsim/sweep.py`: `sweeprun_result` /
      `sweeprun_executor_result` stored `max_dd` fields.
  - Problem: report equity rows collapse each quote to midpoint `close`, then
    mark-to-market falls back to that midpoint. Longs are not marked to bid and
    shorts are not marked to ask, so spread-sensitive drawdown is too
    favorable.
  - Desired behavior: carry `bid` and `ask` through equity rows and mark longs
    to executable bid, shorts to executable ask, including taker exit costs.

- Tradebot `min_notional` can override risk and investment caps.
  - Affected paths:
    - `research/gridsim/runner.py`: `start_tradebot` sizing.
    - `research/gridsim/executors/tradebot.py`: validation.
    - `research/gridsim/report.py`: Tradebot config display.
  - Problem: `qty = max(min(risk_qty, max_qty), min_qty)` can force a trade
    above both configured risk and reserved investment. Example:
    `investment = 5`, `min_notional = 10`, `entry = 100` creates a
    10-notional order.
  - Desired behavior: if `min_notional` exceeds risk/investment cap, reject or
    skip the signal with an explicit diagnostic event. Validate
    `min_notional > 0` and display it in reports.

- `pbot` misses crossed add levels.
  - Affected path: `research/gridsim/runner.py`: `manage_pbot` /
    `try_pbot_add`.
  - Problem: only one add level is checked per quote. If price jumps from
    entry through `1R`, `2R`, and `3R` in one quote, only the first add fills,
    so the pyramid basket, shared stop, and later PnL are wrong.
  - Desired behavior: consume all crossed add levels in order on the same
    quote, while recomputing break-even/trailing stop after each add and
    stopping if the next add cannot support the invariant.

- Grid exact level/boundary touches can be missed by raw float comparison.
  - Affected paths:
    - `nuubot/executors/grid/grid.py`: grid level generation.
    - `research/gridsim/runner.py`: `match_one_limit`,
      `boundary_reason`.
  - Problem: binary float levels such as `105.00000000000001` are compared
    directly. A displayed `105` touch may not fill; a displayed `110` boundary
    may not stop.
  - Desired behavior: introduce tick-size rounding or tolerance at level
    generation and comparisons. Add exact-touch tests for fills and boundaries.

### Medium

- Account reserve is only an upfront config gate; no runtime margin or
  liquidation accounting exists.
  - Affected paths:
    - `research/gridsim/account.py`: `Account.reserve`.
    - `research/gridsim/runner.py`: runner initialization reserve.
  - Problem: leverage only allows `investment <= starting_equity * leverage`.
    Equity losses, open exposure, fees, and liquidation never feed back into
    account availability.
  - Desired behavior: add a trade/exchange/account simulator layer that tracks
    runtime exposure, equity, margin, available balance, and liquidation or
    margin-stop behavior before using leverage results for conclusions.

- pbot and tradebot sizing ignore modeled costs.
  - Affected paths:
    - `research/gridsim/runner.py`: `start_pbot`, `start_tradebot`.
    - `research/gridsim/ledger.py`: `Ledger.fill`.
    - `research/gridsim/account.py`: `fill_price`, `fee`.
  - Problem: risk and investment caps use raw entry/add/stop distances. Actual
    fills include slippage and fees, so a nominal `1%` risk stop can exceed
    `1%`; a basket sized to configured investment can exceed it after costs.
  - Desired behavior: size using expected modeled entry and exit fill prices
    plus fees, or make risk/investment definitions explicitly pre-cost and
    store post-cost risk facts separately.

- pbot validation allows impossible derived prices and bad quantities.
  - Affected paths:
    - `research/gridsim/executors/pbot.py`: validation.
    - `research/gridsim/runner.py`: `start_pbot`.
    - `research/gridsim/ledger.py`: `Ledger.order`.
  - Problem: positive entry and add multiples are validated, but derived short
    add prices can become zero/negative. The planned-notional denominator can
    become zero/negative and create bad `max_qty` or negative orders.
  - Desired behavior: validate derived stop/add prices for both long and short
    plans before running. Ledger/order should reject non-positive quantity and
    price.

- Tradebot silently drops zero/missing ATR signals.
  - Affected paths:
    - `research/gridsim/runner.py`: `start_tradebot`.
    - `research/gridsim/signalers/emacross.py`: signal ATR mapping.
  - Problem: if ATR is missing or zero, `start_tradebot` returns without an
    event. The pending signal is cleared, making warmup/data problems look like
    ordinary no-trade periods.
  - Desired behavior: emit `signal_skip` with reason `missing_atr` or
    `invalid_atr`, consistent with ATR-bound grid warmup handling.

- Overall APR excludes idle backtest time.
  - Affected paths:
    - `research/gridsim/report.py`: `stats_from_rows`,
      `botruns_duration_seconds`.
    - `research/gridsim/metrics.py`: `simple_apr_pct`.
  - Problem: APR annualizes over first botrun start to last botrun stop, not
    the configured date window. Strategies that trade briefly can show
    inflated APR in sweeps.
  - Desired behavior: store/report both active-time APR and window APR, and
    use window APR for cross-sweep comparisons.

- Side-specific drawdown fields are not comparable to overall drawdown.
  - Affected paths:
    - `research/gridsim/report.py`: `stats_from_rows`, `side_stats`.
    - `research/gridsim/sweep.py`: fixed result columns such as
      `long_max_dd` and `short_max_dd`.
  - Problem: overall `max_dd` can use equity series, while `long_max_dd` and
    `short_max_dd` are closed-botrun sequence drawdowns with starting equity
    `0`. They ignore open mark-to-market risk and taker exit cost.
  - Desired behavior: rename these as botrun-sequence side drawdowns or compute
    side-specific executable equity drawdowns.

- Drawdown percentage can use the wrong denominator.
  - Affected path: `research/gridsim/report.py`: `drawdown_stats`.
  - Problem: drawdown percent uses the final high-water denominator after the
    loop, so a later peak can dilute an earlier maximum drawdown percentage.
  - Desired behavior: store the denominator at the moment the max drawdown is
    observed.

- Maker limit fills can violate limit price.
  - Affected paths:
    - `research/gridsim/runner.py`: `match_one_limit`.
    - `research/gridsim/ledger.py`: `Ledger.fill`.
    - `research/gridsim/account.py`: `fill_price`.
  - Problem: limit orders trigger at `order.price`, then adverse slippage is
    applied even for maker fills. A buy limit can fill above its limit and a
    sell limit below it.
  - Desired behavior: centralize fill semantics in an exchange simulator.
    Maker limit fills should never be worse than the limit price; slippage
    rules should distinguish maker, taker, market, stop-market, and gap fills.

- Canceled unfilled grid orders disappear from botrun/report attribution.
  - Affected paths:
    - `research/gridsim/order.py`: no creation/cancel timestamps.
    - `research/gridsim/report.py`: `lifecycle_botruns`, positions/order
      tables.
  - Problem: canceled orders that never created positions or fills are not
    attributed to a botrun and are hidden in drilldowns, so botrun order counts
    can disagree with ledger truth.
  - Desired behavior: add order lifecycle timestamps and attribute orders by
    creation/cancel/fill time to executor lifecycle windows.

### Low / Auditability

- pbot and tradebot trailing stop movement is not emitted or rendered.
  - Affected paths:
    - `research/gridsim/runner.py`: `trail_pbot_stop`,
      `trail_tradebot_stop`.
    - `research/gridsim/executors/pbot.py`: chart display.
    - `research/gridsim/executors/tradebot.py`: chart display.
  - Problem: state trails internally, but only initial and final stop values
    are visible. This makes no-loss-after-`1R` and trailing-stop behavior hard
    to audit from charts.
  - Desired behavior: emit stop-move events and render stop-path lines.

- Grid level report uses template entry price for signal-driven runs.
  - Affected paths:
    - `research/gridsim/report.py`: config table and grid level table.
    - `research/gridsim/runner.py`: actual entry stored on
      `executor_start`.
  - Problem: signal-driven and ATR-bound grids rebuild plans from actual
    executable quote price, but some report calculations still use static
    `grid.entry_price`.
  - Desired behavior: use lifecycle `executor_start.entry` for per-botrun
    level/PnL reporting, or clearly label static config rows as template-only.

- Run-local ledger DB cannot identify executors directly.
  - Affected path: `research/gridsim/botmanager.py` ledger schema/storage.
  - Problem: one ledger row is written per executor but does not include
    `executor_index`, `executor_name`, or `executor_title`. Consumers must
    infer from insert order or parse position IDs.
  - Desired behavior: store executor identity on run-local ledger rows,
    matching sweep executor fact tables.

### Suggested Repair Order

1. Introduce or extract a deterministic trade/exchange simulator layer:
   order submission, quote processing, fills, cancels/rejections, fees,
   slippage, tick/lot/min-notional, stop-market gap behavior, and bid/ask
   mark-to-market.
2. Fix executable stop fills and bid/ask equity marking before trusting
   executor comparisons.
3. Fix tradebot `min_notional` and cost-aware risk sizing.
4. Fix pbot multi-level add crossing and derived-price validation.
5. Add tick-size/tolerance handling for grid comparisons.
6. Add audit events for trailing stop moves and skipped invalid signals.
7. Rerun key sweeps only after the execution/accounting fixes land; prior
   sweep PnL/DD may be optimistic.

## Six-Regime Sweep Notes

- These notes were moved out of `HANDOFF.md` so the root handoff can stay
  focused on the root Nautilus proof lane.
- GridSim Sweep 1 was rerun over six BTCUSDT market-regime quarters:
  - Classic bull: 2020-10-01 to 2020-12-31.
  - Volatile bull: 2021-01-01 to 2021-03-31.
  - Modern bull: 2024-01-01 to 2024-03-31.
  - Crash quarter: 2021-04-01 to 2021-06-30.
  - Black swan bear: 2022-04-01 to 2022-06-30.
  - Recent bear: 2025-10-01 to 2025-12-31.
- Sweep 1 currently expands to 36 runs:
  `6 windows x 3 ema_fast values x 2 ema_regime values`.
- Sweep 1 `sigdir_pct` is back to `5`.
- Missing BTCUSDT `1m` Nautilus quote-catalog months were generated from
  native Binance `1m` ZIP/parquet inputs only. Do not derive these periods from
  `1s` data.
- Six-regime Sweep 1 completed 36/36. Executor 1 is the candidate path:
  - Combined PnL: -6138.22, average DD 311.71, worst DD 770.27.
  - Executor 1 PnL: 2401.53, average DD 264.35, worst DD 449.80.
  - Executor 2 PnL: -8539.75, average DD 346.32, worst DD 581.28.
- Executor 2 / opposite-side execution is research-only evidence for now.
  It consistently drags down the combined result and should not be treated as
  a deploy candidate.
- Best cross-regime Executor 1 settings:
  - `11/21 r200`: total PnL 1109.98, average DD 222.61, worst DD 380.63,
    positive in 6/6 periods.
  - `9/21 r200`: total PnL 992.31, average DD 220.16, worst DD 267.85,
    positive in 6/6 periods.
  - `7/21 r200`: total PnL 504.77, average DD 255.84, worst DD 449.80,
    positive in 5/6 periods.
- `11/21 r200` has the best raw PnL, but `9/21 r200` is more resilient for
  leverage because its worst drawdown is materially lower.
- Post-run analysis found the `11/21 r200` worst drawdown came from a multi-day
  whipsaw cluster in 2021 Q1, not a single bad wick. A short same-side entry
  cooldown after a `lower_bound` loss looks promising:
  - Approximate 12h cooldown improved `11/21 r200` total PnL from 1109.98 to
    1202.17 and reduced botrun-sequence worst DD from 249.34 to 157.14.
  - Longer cooldowns begin skipping recovery winners.
  - This is an approximation from completed botrun sequences, not yet a true
    simulator rerun.
- GridSim entry cooldown is documented as a learning but not implemented.
  It should be risk-owned: executors report stop reason, side, stop time, and
  realized PnL; risk decides whether a new executor lifecycle may start.
- Latest six-regime sweep verification:

```bash
uv run python -m compileall nuubot/signalers/emacross/emacross.py scripts/kline2quotes.py
./gridsim.sh sweep run 1 --workers 8
```

- Result: Sweep 1 completed 36/36 six-regime runs in about 253.8s after the
  quote-catalog and EMA as-of sorting fixes.
- Next research action: implement risk-owned same-side entry cooldown after
  `lower_bound` losses, start with about 12h, then rerun Sweep 1 against the
  six regime periods to replace the current approximation with simulator
  evidence.

## Current Work

- Status: code and reruns complete for `pbot` v1 and Sweep 2 comparison;
  adversarial review agents are checking code/results before final conclusion.
- Task: start the post-documentation work by making sweep results easier to
  summarize and compare before implementing `pbot`.
- Completed changes:
  - root `AGENTS.md` now points GridSim readers to
    `workspace/research/gridsim/AGENTS.md`;
  - `workspace/research/gridsim/AGENTS.md` points sweep/test evidence readers
    to `workspace/research/gridsim/sweeps/AGENTS.md`;
  - `workspace/research/gridsim/sweeps/AGENTS.md` is the quick index for sweep
    purpose, variations, and result summaries;
  - Sweep 1 is documented as a baseline smoke test for simple EMA-cross plus a
    grid executor with mirrored/opposite-side executor, not a profitability
    claim;
  - added `workspace/research/gridsim/sweeps/AGENTS.md` with Sweep 1 context,
    quick commands, raw SQLite query, and current Executor 1 baseline;
  - added `./gridsim.sh sweep summary [sweep_id] [--executor N] [--sort KEY]
    [--limit N]`;
  - sweep summaries now read config parameters plus compact stats from
    `sweeprun.result_json`;
  - future sweep DB rows now store compact config and per-executor stats;
  - fixed `write_result()` so sweep DB writers can receive executor stats
    without returning full chart/report payloads.
- SQL/heatmap requirement now captured: sweep configs/results should be
  queryable with simple SQL columns, for example `ema_fast`, `ema_slow`,
  `ema_regime`, `net_profit`, and `max_dd`, so result surfaces can plot
  2D/3D parameter heatmaps.
- SQL query views are now available after DB init:
  - `sweeprun_summary` for combined run metrics;
  - `sweeprun_executor_summary` for per-executor metrics.
- Verified query shape:

```sql
select run_no, ema_fast, ema_slow, ema_regime, net_profit, max_dd
from sweeprun_summary
where sweep_id = 1
order by net_profit desc;
```

- Verified Executor 1 baseline query:

```sql
select run_no, executor_index, ema_fast, ema_slow, ema_regime, net_profit, max_dd
from sweeprun_executor_summary
where sweep_id = 1 and executor_index = 1
order by net_profit desc;
```

- Drawdown is now stored in summary stats. `max_dd`/`max_dd_pct` use
  equity-series drawdown over quote-time equity. Botrun-sequence drawdown is
  retained separately as `botrun_max_drawdown` and
  `botrun_max_drawdown_pct`.
- Reran Sweep 1 with equity-series DD:
  `./gridsim.sh sweep run 1 --workers 8`.
- Sweep 1 rerun result after adversarial fixes: 12/12 complete, wall time
  `102.980476s`.
- Best Sweep 1 Executor 1 baseline for `pbot` comparison is `sr_1_3` /
  `sr_1_4`: `net_pnl = 224.10924304`, `apr_pct = 9.26918044`,
  equity `max_dd = 139.22173474`, `max_dd_pct = 1.37151683`,
  `wins = 8`, `losses = 1`.
- Root `AGENTS.md` now only points GridSim readers to the research workspace
  notes; it does not yet contain the full strategy-principle cleanup.
- Verification passed:
  - `uv run python tests/test_gridsim.py`
  - `uv run python -m compileall research/gridsim tests/test_gridsim.py`
  - `git diff --check`
  - direct SQLite queries against `sweeprun_summary` and
    `sweeprun_executor_summary`
- Completed task:
  - created the first `pbot` executor;
  - correction from user: `pbot` is its own executor, not a DCA bot and not a
    grid-bot variant. It may reuse small code snippets, but it must not depend
    on grid-bot execution semantics such as grid cycling, grid exits, or
    opposite executor behavior;
  - created Sweep 2 using the same BTCUSDT data, date windows, and EMA-cross
    signaler family as Sweep 1, with `opp_executor = false`;
  - reran Sweep 1 and ran Sweep 2;
  - compared Sweep 2 `pbot` results against Sweep 1 Executor 1 using
    `sweeprun_executor_summary`.
- Implementation checkpoint:
  - `pbot` config no longer synthesizes or depends on `[executor.grid]`;
  - `pbot` has independent entry/add/stop/exit execution behavior and does not
    create grid-exit orders;
  - first add is skipped unless the current quote can support a modeled
    break-even-or-better stop after fees/slippage assumptions;
  - pbot stops fill at the modeled stop price in backtests, so a normal
    post-add stop models break-even-or-better behavior; gaps/slippage remain
    the external exception;
  - pbot initial size is capped against the planned entry/add price ladder so
    the full cascade stays within configured `investment`;
  - `pbot` chart/report display is a separate presentation path, not the grid
    overlay path;
  - equity-series drawdown marks longs to executable bid and shorts to
    executable ask, including modeled taker exit costs;
  - Sweep 2 config exists at `workspace/research/gridsim/sweeps/s2.config.toml`;
  - verification passed:
    `uv run python tests/test_gridsim.py`,
    `uv run python -m compileall research/gridsim tests/test_gridsim.py`,
    and `git diff --check`.
- Sweep 2 rerun result after adversarial fixes: 12/12 complete, wall time
  `61.064139s`.
- Best `pbot` run is `sr_2_6`, Q1 2025, `ema_fast = 11`,
  `ema_regime = 200`: `net_pnl = 186.28100901`,
  `apr_pct = 7.70824037`, equity `max_dd = 175.75492479`,
  `max_dd_pct = 1.73173689`, `profit_factor = 2.07016918`,
  `wins = 5`, `losses = 9`, `flats = 10`.
- Aggregate matched comparison across 12 date/EMA rows:
  - Sweep 1 Executor 1 grid: sum `net_pnl = 1069.18`,
    average `max_dd = 172.46`, worst `max_dd = 227.32`;
  - Sweep 2 `pbot`: sum `net_pnl = 430.88`, average `max_dd = 183.17`,
    worst `max_dd = 245.27`;
  - `pbot` beat grid on profit in 4/12 matched rows and on drawdown in 6/12.
- Current result observation: grid Executor 1 remains better overall for this
  controlled comparison. `pbot` v1 is not a better baseline yet, but after the
  stop fix it has more flats instead of post-add losses and improved profit.
  It still needs more entry/exit/risk tuning.
- Next actions if interrupted now:
  - commit and push the current verified worktree if not already done;
  - final response can report that grid beats `pbot` v1 overall and summarize
    the metrics above.

## Result Exploration Design Notes

- Do not think of the future result explorer as only a precomputed OLAP cube.
  The goal is ad hoc analysis over rich sweep JSON, where JSON fields can become
  dimensions/measures on demand.
- Result storage should support both:
  - visual drag/drop exploration that generates SQL dynamically;
  - LLM-driven research loops that query prior results, identify promising
    regions or failure modes, propose remix sweeps, rerun them, and query
    again.
- Keep full JSON artifacts as canonical evidence. Add query/index layers around
  JSON rather than flattening away important context.
- Likely future shape:
  - stable views for common fields such as `ema_fast`, `ema_slow`,
    `ema_regime`, `net_profit`, `max_dd`, and executor-level metrics;
  - tags for grouping/filtering sweep families such as `smoke`, `baseline`,
    `pbot`, `grid`, `risk-test`, `emacross`, and `no-opp`;
  - JSON-path indexing or equivalent for arbitrary fields so custom signalers,
    custom executors, and arbitrary parameter combinations can be queried
    without schema redesign.
- Example target query shape:

```sql
select ema_fast, ema_slow, ema_regime, net_profit, max_dd
from sweeprun_summary
where sweep_id = 1;
```

- Implementation note: SQL views now cover common fields in
  `sweeprun_summary` and `sweeprun_executor_summary`. The broader
  JSON-path/flex/tag design should be settled before expanding beyond common
  fields.

## Decisions

- GridSim is isolated research in this `master` worktree. Experimental
  simulator/report code can live here until it proves useful.
- Common logic belongs in shared `nuubot/**` code. If GridSim finds a common
  bug or useful small primitive, fix it in this worktree and keep the patch
  easy to carry back into the shared `master` proof lane.
- Grid math is shared now. GridSim calls
  `nuubot.executors.grid.GridExecutor`; it does not carry a duplicate
  `grid.py`.
- `GridExecutorConfig.reserve_pct` defaults to `0` so existing shared behavior
  stays unchanged. GridSim configs pass `reserve_pct = 5`.
- `research/gridsim` is no longer a nested project. It has no local
  `pyproject.toml`, `uv.lock`, `.venv`, local wiki, local workspace, local
  README, or local AGENTS file.
- GridSim uses the repo-root venv through `uv run` from the repo root.
- GridSim must be structured for sweeps. Simulation computes facts, storage
  saves facts, report/chart read saved facts and render views on demand.
- `run` should not build chart payloads or HTML by default. It should write
  DB rows plus a small summary/debug JSON. `report` should generate the heavy
  `bot_<id>.html` and chart payload only when requested.
- Sweep terms follow the `nuubot` reference:
  - `sweep`: one batch/group/template expansion.
  - `sweeprun`: one concrete parameter set over one symbol/window period.
  - `botrun`: one actual executor lifecycle inside a sweeprun.
- `./gridsim.sh sweep run <id> --workers N` now rebuilds generated sweeprun
  folders from `workspace/research/gridsim/sweeps/s<id>.config.toml`, runs all
  generated sweepruns, and records per-run/total timing in `sweeps.db`.
- `./gridsim.sh sweeprun run <sweep_id> <run_no>` runs one generated config
  from a clean folder for debugging.

## Strategy Direction

- Align research with "best loser wins" style risk control: the goal is not to
  avoid all losses, but to make losses small, bounded, repeatable, and
  survivable while allowing occasional large winners.
- Do not average down or add exposure because a losing trade "should come
  back." Add exposure only after the market confirms the trade.
- Treat flat outcomes as acceptable wins when risk was reduced as planned.
- Evaluate edge over many trades and multiple sweeps, not by one trade or one
  date window.
- Prioritize evidence for max drawdown, worst trade, average loss,
  consecutive losses, expectancy, payoff ratio, profit factor, return skew, and
  time in drawdown alongside net profit and win rate.

## Sweep 1 Notes

- Config: `workspace/research/gridsim/sweeps/s1.config.toml`.
- Purpose: EMA-cross grid parameter expansion over Q1 and Q2 2025 BTCUSDT.
- Grid: `ema_fast = 7, 9, 11`, `ema_regime = 100, 200`, two date windows.
- Output: 12/12 complete under
  `workspace/research/gridsim/sweepruns/sr_1_<n>/`.
- Best run pair: `sr_1_3` / `sr_1_4`, Q1 2025, `ema_fast = 9`,
  `ema_regime = 100/200`, `net_pnl = 44.41397876`,
  `apr_pct = 1.83696655`.
- `ema_regime = 100` vs `200` can change emitted signal counts, but in Sweep 1
  it did not change consumed executor lifecycles or PnL for paired runs.
- Quick ranking query:

```bash
sqlite3 -header -column workspace/research/gridsim/sweeps.db \
  "select run_no, run_id, json_extract(result_json,'$.stats.botruns') as botruns, json_extract(result_json,'$.stats.net_pnl') as net_pnl, json_extract(result_json,'$.stats.net_profit_pct') as net_pct, json_extract(result_json,'$.stats.apr_pct') as apr_pct, json_extract(result_json,'$.timing_seconds') as seconds from sweeprun where sweep_id=1 order by net_pnl desc;"
```

## Current Status

- Source layout is now:

```text
research/
  gridsim/
    executors/
    signalers/
    gridsim.py
    ...
```

- Durable docs live in:
  - `wiki/research/gridsim/index.md`
  - `wiki/research/gridsim/requirements.md`
  - `wiki/research/gridsim/architecture.md`
- Templates live in `workspace/research/gridsim/templates/` as seeds.
- Active bot configs live beside their artifacts as
  `workspace/research/gridsim/bot_<id>/config.toml`.
- Result folders use:

```text
workspace/research/gridsim/bot_<id>/
  config.toml
  bot_<id>.html
  bot_<id>.db
  bot_<id>.json
  playwright/
```

- Report format remains: title, overall summary, per-executor summaries, chart,
  expand/collapse controls, executor table, botruns, configuration, grid
  levels, positions, orders, and fills.
- Report headline wins/losses are by botrun. One `executor_start` to
  `executor_stop` lifecycle is one botrun; internal grid positions remain
  drill-down detail.
- Report charts render two price panels, each with an equity panel, plus one
  volume panel. ECharts auto-scales price axes from rendered candles.
- Report charts now use shared `nuubot.core.chart_settings` defaults, matching
  the root `nuubot2` MT5-outline report look.
- Volume panels use real Binance kline parquet volume from
  `C:\workspace\data\parquet\<SYMBOL>\1s\` when available. Quote-row counts
  are not used as fake volume.
- Chart generation fails loudly when generated OHLC is impossible or outside
  source quote ranges. Do not clamp/filter/smooth bad values; fix the source
  data or calculation.
- EMA-cross uses the standard `nuubot.signalers.emacross.emacross`
  `build_emacross_rows()` and `check()` path. GridSim does not own separate
  EMA-cross math.
- EMA fast/slow lines and bull/bear crossover X markers belong to the EMA-cross
  signaler's chart display and are rendered on each executor price panel. Each
  grid bounds box has a botrun label like
  `#15 Long +34 (5.00%) [3.45%]` at the top.
- Performance and Win/Loss cards now include precomputed Net Profit % and APR.
  Botrun tables and box labels also include botrun-level Net Profit % and APR.
  APR is simple annualization from elapsed duration; HTML and chart JS only
  display precomputed primitives/text.
- Many-level GridSim runs are proven through 41 levels. Equity chart series
  keep realized closed-position cash separately and only retain open position
  state while precomputing the report series.
- `general.opp_executor` controls the opposite-side executor. Missing defaults
  to `false`; `true` creates Executor 2 as an opposite-side grid with no
  separate config. It starts from the same signal as Executor 1 and stops on
  the same primary boundary/run-end timestamp.
- Bot 8 and bot 9 now use the nested GridSim config shape:
  `[signaler] signal_kind = "emacross"` with active params under
  `[signaler.emacross]`, and `[executor] executor_kind = "grid"` with active
  params under `[executor.grid]`. Unused sibling sections such as
  `[executor.trade]` may remain in the file for quick switching, but only the
  active kind is loaded and validated.
- Bot 8 and bot 9 use `opp_executor = true`, `ema_fast = 9`, `ema_slow = 21`,
  `interval_signal = "1h"`, `ema_regime = 200`, `interval_regime = "4h"`,
  `sigdir_pct = 5`, and `oppdir_pct = 10`. Executor 1 follows the closed-bar
  signal side; Executor 2 is generated as the opposite-side grid for proof work
  before parameter tuning.
- Signal timing is explicit: `crossover_bar_ts` is the closed bar where EMA
  crossed, `signal_bar_ts`/`signal_ts` is the next bar open, and executor entry
  requires `entry_ts > signal_ts`.
- Signal-driven grid bounds are per botrun. Upper/lower/levels are recalculated
  from the actual entry quote after the signal; long uses ask, short uses bid.
  Template `grid.entry_price` is only fallback/display for these runs.
- Each `signal_id` is consumed once to start Executor 1, plus Executor 2 when
  `opp_executor = true`. Stale signals while a configured executor set is
  active do not re-enter.
- Bot JSON now stores `signaler_rows[]`, `signals[]`, and both executors'
  lifecycle `events[]` with signal timing fields.
- Research-local `account.py`, `ledger.py`, `position.py`, `order.py`, and
  `fill.py` remain only because `nuubot2` does not yet have canonical shared
  owners for those objects.
- Current legacy `./gridsim.sh run <id>` still does too much in one synchronous path:
  load config, run replay, build chart payload, write JSON/HTML, write SQLite
  rows, and copy the DB. This is acceptable for one-off visual proof but wrong
  for sweep throughput.
- Sweep result layout is now:

```text
workspace/research/gridsim/
  sweeps/s1.config.toml
  sweeps.db
  sweepruns/sr_1_3/
    sr_1_3.config.toml
    sr_1_3.db
    sr_1_3.html
    sr_1_3.json
```
- Target module ownership:

```text
research/gridsim/
  runner.py      # run one concrete config, no files/html
  results.py     # turn RunOutput into stats/botruns/events rows
  storage.py     # SQLite writes/reads
  report.py      # HTML tables from stored data
  chart.py       # chart payload from stored data, report-only
  botmanager.py  # CLI orchestration
  sweep.py       # expand/run/purge sweep rows
  sweeprun.py    # run one generated config from a clean folder
  sweeps.py      # small sweep CLI wrapper
```

- Target command shape:

```powershell
./gridsim.sh run 8
# DB + small summary/debug JSON only

./gridsim.sh report 8
# generate bot_8.html/chart payload only when requested

./gridsim.sh sweep run 1 --workers 8
./gridsim.sh sweep purge 1
./gridsim.sh sweep list
./gridsim.sh sweeprun run 1 7
```

- Target DB concepts:

```text
sweep
sweeprun
botrun
executor
position
order
fill
event
```

- First implementation step should split current `write_result()` into:
  `write_run_result()` for DB + lightweight summary JSON and `write_report()`
  for chart + HTML.

## Active Agents

- None.

## Blockers

- None.

## TODO

- Sweep summary follow-up: quick-start notes and `sweep summary` are now in
  place. Later, consider a normalized sweep-summary table/view and adding
  drawdown metrics to stored summary facts; current summary facts live in
  `sweeprun.result_json`.
- Pyramid executor research: `pbot` v1 exists as a distinct executor based on
  defensive pyramiding. This is not a DCA bot. It must cascade entries only
  when the active setup is already winning. Initial position is small and
  signal-backed; add only to winners at predefined `R` milestones; never
  average down by default. Once the setup is past the first entry and has
  earned the first cascade/add, the planned stop state should make the combined
  setup breakeven or profitable; from that point there should be no modeled
  chance of losing the setup, except for unforeseen slippage or gaps in
  abnormal/black-swan market conditions. That exception must be tracked
  separately from normal modeled strategy loss. Move stops after each add so
  remaining risk shrinks, reaches breakeven, or locks profit; cap risk per
  setup, total exposure, max adds, daily loss, bot drawdown, and
  consecutive-loss pause. Next variants should cover risk percent, add spacing,
  add size, fixed/ATR/structure stops, ATR/EMA/swing trailing, max adds,
  signal-flip/time/regime exits, and regime filters.
- Recommended next order: promote confirmed strategy principles from this
  temporary handoff into durable docs, then tune `pbot` variants and implement
  the risk-owned cooldown learning.
- Sweep summaries are now easy to query with `./gridsim.sh sweep summary`;
  use that command to compare future sweeps/runs.
- `pbot` intent: first entry is deliberately small; if the setup wins and
  reaches predefined milestones, add on, then add on again while moving stops
  so the combined setup cannot model a normal loss after the first cascade.
- `pbot` Sweep 2 exists using the same BTCUSDT data, date windows, and
  EMA-cross signaler family as Sweep 1 with `opp_executor = false`. Do not add
  the opposite executor to the first pyramid comparison.
- Pyramid sweep comparison question: with the same signaler and same market
  periods, does `pbot` beat the Sweep 1 grid executor side on both profit and
  drawdown? Compare against Sweep 1 Executor 1 rather than the combined
  opposite-executor result.
- Sweep 2 intent: same conditions and data as Sweep 1, with the primary
  difference being grid bot executor versus `pbot` executor.
- Future sweeps should test risk-management effectiveness: reducing drawdown,
  bounding worst trade/consecutive losses, improving payoff/expectancy, and
  maximizing profits without allowing uncontrolled losses.
- Also run controlled signaler/regime sweeps: keep the executor and executor
  settings fixed, then vary signaler, signal parameters, regime filter, or
  market-condition filter to see how entry quality affects profit, drawdown,
  and loss profile.
- Result storage must support LLM-driven exploration, not only visualization:
  query prior sweeps, identify promising regions/failure modes, propose remix
  sweeps, rerun them, and requery results. Keep rich JSON artifacts, but make
  fields discoverable/queryable enough for agents to reason over parameters,
  metrics, tags, regimes, custom signalers, custom executors, and arbitrary
  parameter combinations.

## Simulator Runner Update - 2026-07-10

- Current manual runner/executors remain the parity baseline. New simulator
  executor kinds are `simgridbot`, `simpbot`, and `simtradebot`, routed through
  `research/gridsim/simrunner.py` by `research/gridsim/runner_select.py`.
- `research/gridsim/executor_registry.py` owns the executor family mapping:
  `simgridbot -> grid`, `simpbot -> pbot`, and
  `simtradebot -> tradebot`. The sim kinds reuse existing TOML child sections
  (`[executor.grid]`, `[executor.pbot]`, `[executor.tradebot]`) so sweeps can
  be cloned by changing `executor_kind`.
- `SimAccount` owns order crossing, fills, cancellations, rejections, fees, and
  slippage, but writes through to the existing per-executor `Ledger`, `Order`,
  `Fill`, and `Position` shapes so reports and sweep fact tables continue to
  work. Report-visible equity/drawdown still comes from existing ledger-based
  `account_series()`.
- Quote processing snapshots already-open orders at the start of each quote;
  callback-created resting orders are not eligible until the next quote.
  Signal entries preserve no-lookahead: same-timestamp signal/quote does not
  enter on that quote.
- New smoke sweeps:
  - Sweep 8: manual grid, January 2021, Sweep 1 core settings.
  - Sweep 9: `simgridbot`, January 2021, same settings as Sweep 8.
  - Sweep 10: manual grid, Q1 2021, Sweep 1 core settings.
  - Sweep 11: `simgridbot`, Q1 2021, same settings as Sweep 10.
  - Sweep 12: `simpbot`, January 2021, Sweep 2 core settings.
  - Sweep 13: `simtradebot`, January 2021, Sweep 3 core settings.
- Sweeps 8-13 completed and populated `sweeprun_executor_summary`. Manual/sim
  grid pairs matched numerically for these smoke windows; executor names differ
  as intended (`gridbot` versus `simgridbot`).
- Post-implementation adversarial code audit found and this pass fixed:
  bid/ask drawdown marking in `report.equity_quote_rows()`, multi-level
  `simpbot` gap adds in one quote, and detailed family executor validation
  during sweep expansion.
- Proof commands run for this update:
  - `uv run python -m compileall research/gridsim tests/test_gridsim_simrunner.py`
  - `uv run python -m unittest tests.test_gridsim_simrunner -v`
  - `uv run python tests/test_grid_executor.py`
  - `./gridsim.sh sweep run 8`
  - `./gridsim.sh sweep run 9`
  - `./gridsim.sh sweep run 10`
  - `./gridsim.sh sweep run 11`
  - `./gridsim.sh sweep run 12`
  - `./gridsim.sh sweep run 13`
  - `uv run python -m unittest tests.test_gridsim -v` passed 27/28 tests and
    retained the known date-window expectation failure below.
  - `./sqlite.sh "select sweep_id, run_no, executor_id, executor_name, executor_kind, datename, round(net_pnl, 8) as net_pnl, round(max_dd, 8) as max_dd, botruns, fills from sweeprun_executor_summary where sweep_id between 8 and 13 order by sweep_id, executor_id;"`
- Known caveat: `uv run python -m unittest tests.test_gridsim -v` still has an
  existing date-window expectation failure in
  `test_kline_files_can_require_complete_signal_window`; current date-only end
  semantics include the full end day, so `2025-03-01` requires the March
  parquet file.

## Transaction / Sizing Audit - 2026-07-10

- Full transaction reconciliation across all completed sweeps `1` through `13`
  passed with no issues:
  - `975` sweepruns checked;
  - `1,045` executor ledgers checked;
  - `160,546` positions checked;
  - `389,654` orders checked;
  - `321,092` fills checked;
  - no missing per-run DBs;
  - no open position rows or open order rows at run end;
  - no mismatches in order/fill references, quantities, sides, fees, ledger PnL,
    summary counts, `net_pnl`, `net_profit_pct`, APR formula, or ending equity.
- Manual grid versus `simgridbot` smoke parity:
  - `sr_8_1` versus `sr_9_1` and `sr_10_1` versus `sr_11_1` have identical
    fill and position economic signatures.
  - Order row sequence differs, but the multiset of economic order signatures
    is identical. This is not a PnL/accounting mismatch; it reflects ordering
    differences in persisted orders.
- Drawdown reporting caveat found during the audit:
  - Stored `max_dd` / `max_dd_pct` use all quote events from
    `report.equity_quote_rows()`.
  - JSON/HTML chart equity arrays are display-timeframe series from
    `chart.chart_view_payload()` (`15m`, `1h`, `4h`, `1d`) and can use
    close-based kline rows for chart rendering.
  - Sampled runs did not reproduce stored max DD from the chart equity arrays;
    the chart can understate or slightly shift drawdown versus the stored
    summary metric. Treat stored summary facts as the metric source. Later,
    either expose an exact audit equity series or label chart equity as
    display-resolution equity.
- Normalization guidance from the adversarial results audit:
  - return percent is `net_pnl / starting_equity * 100`;
  - simple APR is annualized from return percent and elapsed seconds;
  - max drawdown percent should not be annualized;
  - use worst or stressed observed `max_dd_pct` across comparable windows before
    computing a size multiplier such as `target_dd_pct / stressed_dd_pct`;
  - do not scale a negative-expectancy strategy just because drawdown is low.
- Current result read:
  - Sweeps `8`-`13` are plumbing/simulator smoke tests, not sizing evidence.
  - Sweep `3` tradebot event-window totals look strong, but Sweep `6` yearly
    validation is negative in aggregate, so compare exact parameter combos
    across common windows before sizing.
  - Best current yearly tradebot candidate in
    `sweep_yearly_param_combo`: `ema_fast=7`, `ema_slow=21`,
    `ema_regime=200`, `atr_multiple=1.0`, `reward_r_multiple=3.0`;
    five-year total PnL `2055.36`, worst year `-1037.80`, worst max DD
    `12.60%`, profitable years `4/5`.
- Metrics still needed before capital/risk sizing decisions:
  average exposure percent, peak exposure percent, time in market percent, max
  concurrent positions/botruns, actual notional per entry/fill, fees/slippage as
  a percent of gross profit, return on average/max capital used, and stitched
  multi-window equity-curve drawdown.

## APR / Summary Metric Update - 2026-07-10

- Summary-level APR semantics changed from active botrun-span APR to configured
  window APR:
  - `net_profit_pct = net_pnl / starting_equity * 100`;
  - `apr_pct = net_profit_pct * 31,536,000 / duration_seconds`;
  - `duration_seconds` is the configured `general.start` to `general.end`
    window when parseable;
  - date-only `end` includes the whole end day, matching data loading semantics;
  - `active_duration_seconds` is the merged union of botrun active intervals;
  - `apr_basis` records `window` or fallback `botrun`.
- Existing `sweeprun_result` and `sweeprun_executor_result` rows are migrated in
  `SweepManager.init_db()` when `apr_basis` is not already `window`. The
  backfill preserves the old duration into `active_duration_seconds` before
  recalculating window `duration_seconds` and `apr_pct`.
- Adversarial audit fixes applied:
  - `drawdown_stats()` now computes `max_pct` as the maximum per-step
    drawdown percentage using the peak at the drawdown moment, not
    `max_drawdown / final_peak`;
  - `active_duration_seconds` now merges overlapping botrun intervals instead
    of using first-start to last-stop span.
- Smoke sweeps `8` through `13` were regenerated after the APR and drawdown
  fixes. Verification query showed all `1,045` executor fact rows have
  `apr_basis = 'window'`.
- Proof commands run:
  - `uv run python -m unittest tests.test_gridsim_simrunner -v` passed `15/15`;
  - `uv run python -m compileall research/gridsim tests/test_gridsim_simrunner.py tests/test_gridsim.py`;
  - `uv run python tests/test_grid_executor.py`;
  - `uv run python -m unittest tests.test_gridsim -v` still has the known
    date-only/March parquet expectation failure in
    `test_kline_files_can_require_complete_signal_window`.

## Fixed-Package Executor Comparison - 2026-07-10

- Use Sweeps `4`, `5`, `6`, and `14` for five-year executor validation. Compare
  fixed packages with `years = 5`; do not cherry-pick one best run per year.
- Strict `profitable_years = 5` returns no executor package.
- Best current fixed package by executor family, using executor index `1` only:
  - `tradebot`: Sweep `6`, `ema_fast=7`, `ema_regime=200`,
    `atr_multiple=1.0`, `reward_r_multiple=3.0`; total PnL `2055.36`,
    average window APR `4.11%`, worst year `-1037.80`, worst DD `1284.58`
    (`12.60%`), profitable years `4/5`, `total_pnl / worst_dd = 1.60`.
  - `pbot`: Sweep `5`, `ema_fast=7`, `ema_regime=100`; total PnL `-10.52`,
    average window APR `-0.02%`, worst year `-204.50`, worst DD `263.72`
    (`2.62%`), profitable years `2/5`, `total_pnl / worst_dd = -0.04`.
  - `grid`: Sweep `4`, `ema_fast=9`, `ema_regime=200`; total PnL `-154.57`,
    average window APR `-0.31%`, worst year `-880.31`, worst DD `915.57`
    (`9.15%`), profitable years `2/5`, `total_pnl / worst_dd = -0.169`.
- Survival-first tradebot alternative: `ema_fast=7`, `ema_regime=200`,
  `atr_multiple=1.5`, `reward_r_multiple=3.0`; lower total PnL `1117.82`,
  better worst year `-815.98`, worst DD `1214.24` (`11.82%`), profitable
  years `4/5`.
- `trailing-tradebot` is a separate executor kind that uses the existing
  tradebot config family but disables fixed take-profit. It trails by `1R` and
  exits when the trailing stop is reached. Sweep `14` reran the same 2021-2025
  yearly BTCUSDT validation as Sweep `6`, with `atr_multiple` in
  `[0.5, 1.0, 1.5, 2.0]` and no RR dimension. Best package:
  `ema_fast=7`, `ema_regime=200`, `atr_multiple=2.0`; total PnL `1938.88`,
  average window APR `3.87%`, worst DD `1230.67` (`11.66%`), profitable years
  `3/5`, `total_pnl / worst_dd = 1.575`.
- Direct best-package comparison: the fixed-target `tradebot` still leads
  `trailing-tradebot` on total PnL and average APR (`2055.36` / `4.11%` vs
  `1938.88` / `3.87%`), while `trailing-tradebot` slightly lowers worst DD
  (`1230.67` vs `1284.58`) and worst DD% (`11.66%` vs `12.60%`). Year detail:
  trailing was better in `2022`, `2023`, and `2024`, but gave back too much in
  `2021` and `2025`.
- Do not use aggregate all-row sweep averages as executor evidence because
  sweep search budgets differ (`grid`/`pbot` each have `6` packages; `tradebot`
  has `72` packages; `trailing-tradebot` has `24` packages). Best-package
  comparisons are useful but carry multiple-comparison bias.
- Adversarial audit fixes during this slice:
  - `SimRunner` now initializes `executor_family`; this fixed the inherited
    runner-method regression caught by `tests.test_gridsim_simrunner`;
  - `SimRunner.start_tradebot()` now uses the shared tradebot target/trailing
    helpers instead of hardcoding a fixed target;
  - the yearly comparison SQL now joins best-package year rows on `ema_slow`;
  - trailing tests cover long, short, and report table rendering.
- Proof commands run:
  - `uv run python -m unittest tests.test_gridsim_simrunner -v` passed `15/15`;
  - `uv run python -m unittest tests.test_gridsim.GridSimTests.test_trailing_tradebot_has_no_fixed_target_and_exits_at_trailing_stop tests.test_gridsim.GridSimTests.test_trailing_tradebot_short_trails_without_fixed_target -v`;
  - `uv run python -m compileall research/gridsim tests/test_gridsim.py tests/test_gridsim_simrunner.py`;
  - `./gridsim.sh sweep run 14 --workers 8` completed `120/120` in
    `2206.144679s`;
- `sqlite3 workspace/research/gridsim/sweeps.db ".read workspace/research/gridsim/sweeps/sweep456_yearly_compare.sql"`.

## Latest Sweep 15 Result Surface

- Added first-class sweep result dimensions in `research/gridsim/sweep.py`:
  `executor_param_name`, `signaler_name` with regime text, `run_name`, and
  `combo_name` backfilled from those fixed columns. Example for Sweep 15:
  `executor_param_name = ATR 1.0 RR 1:3`,
  `signaler_name = EMA Cross 7/21 Regime: EMA 200`, and
  `run_name = ATR 1.0 RR 1:3 | EMA Cross 7/21 Regime: EMA 200`.
- Created `workspace/research/gridsim/sweeps/s15_standard_results.sql`.
  It returns five period rows plus a `2021-2025` rollup row from
  `sweeprun_executor_result`, with no JSON extraction.
- Sweep 15 rerun completed 5/5 in about `73.31s` wall-clock with
  `--workers 5`. Standard report rollup: total net profit `2055.36`,
  gross profit `16055.65`, gross loss `-14000.29`, fees `1031.50`, weighted
  win rate `30.12%`, net profit `20.55%`, APR `4.11%`, worst yearly max DD
  `1284.59`, and worst yearly max DD% `12.60%`.
- Query plan check confirms the report path uses
  `sqlite_autoindex_sweeprun_executor_result_1 (sweep_id=?)` and the
  `sweeprun` primary-key index; observed runtime was about `0.003s`.
- New sweep policy: create a new sweep when the research dimension changes
  (for example Hurst exponent, momentum, new regime gate, new signaler family,
  or new executor behavior). Tweaking values inside an existing variation grid
  can update and rerun that sweep config. Standard comparison output should
  keep both period rows and one grouped rollup row for the same package.

## Resume Order

1. If resuming from this handoff, first check the current diff. Multiple files
   are intentionally changed now: root/research/sweeps AGENTS routing, sweep
   summary code, tests, and this handoff.
2. Use `./gridsim.sh sweep summary 1 --executor 1 --limit 36` for the current
   six-regime Sweep 1 Executor 1 baseline.
3. Promote the confirmed strategy principles
   from this handoff into durable docs (`AGENTS.md`, `wiki/project.md`, or a
   focused wiki page) in a separate cleanup pass.
4. Implement risk-owned same-side entry cooldown after `lower_bound` losses,
   starting around 12h, with executors reporting stop reason, side, stop time,
   and realized PnL.
5. Rerun six-regime Sweep 1 after the cooldown change, then compare against the
   current approximation and decide whether the same risk logic should be
   applied to a `pbot` variant sweep.

## Files Changed

- `HANDOFF-RESEARCH.md`
- `gridsim.sh`
- `pyproject.toml`
- `uv.lock`
- `nuubot/signalers/emacross/emacross.py`
- `nuubot/executors/grid/grid.py`
- `scripts/kline2quotes.py`
- `wiki/kline2quotes.md`
- `tests/test_grid_executor.py`
- `tests/test_gridsim.py`
- `nuubot/core/chart_settings.py`
- `nuubot/proof.py`
- `research/__init__.py`
- `research/gridsim/**`
- `wiki/index.md`
- `wiki/research/gridsim/**`
- `workspace/research/gridsim/.gitignore`
- `workspace/research/gridsim/sweeps/AGENTS.md`
- `workspace/research/gridsim/sweeps/s1.config.toml`
- `workspace/research/gridsim/templates/**`

## Proof

- `uv lock` resolved root dependency set and added `duckdb`.
- `uv run python tests\test_grid_executor.py` passed.
- `uv run python tests\test_gridsim.py` passed, 9 tests.
- `uv run python tests\test_grid_nautilus_manual_verifier.py` passed.
- `uv run python tests\test_emacross_trade_executor_smoke.py` passed.
- `uv run python tests\test_nautilus_signal_tick_observer.py` passed.
- `bash ./gridsim.sh -f smoke_long_grid.toml` returned `bot_id 10` and
  created `workspace/research/gridsim/bot_10/config.toml`.
- `bash ./gridsim.sh run 10` passed and wrote
  `workspace/research/gridsim/bot_10/bot_10.html`.
- `bash ./gridsim.sh run 8` passed and wrote:
  `workspace/research/gridsim/bot_8/bot_8.html`.
- Bot 8 ran after the APR/Net Profit % update:
  `combined_botruns=46`, `positions=644`, `orders=1702`, `fills=1288`,
  `wins=24`, `losses=22`, `net_pnl=240.79338459`,
  `net_profit_pct=2.40793385`, `apr_pct=2.41953898`.
- Bot 9 is the nested-config parity proof. `bash ./gridsim.sh run 9` passed
  with the same full-year stats as bot 8: `combined_botruns=46`,
  `positions=644`, `orders=1702`, `fills=1288`, `wins=24`, `losses=22`,
  `net_pnl=240.79338459`, `net_profit_pct=2.40793385`,
  `apr_pct=2.41953898`.
- Isolated 41-level full-year Bot 8 config variant completed through report
  generation: `combined_botruns=46`, `positions=7179`, `orders=16152`,
  `fills=14358`, `net_pnl=-409.61711868`, `net_profit_pct=-4.09617119`,
  `apr_pct=-4.11591285`.
- Bot 8 signal/cross check from `bot_8.json`:
  `signaler_rows=4320`, `cross_rows=194`, `signals=100`; crossover X markers
  come from standard rows and signal triangles render on the later signal bar,
  offset away from candle high/low.
- Playwright screenshot refreshed at:
  `workspace/research/gridsim/bot_8/playwright/report_full.png`.
- Visual screenshot check: report is readable, chart is nonblank, y-axis is no
  longer flat, MT5-outline candles render, panel labels are `Executor 1` and
  `Executor 2`, overall and per-executor summaries render, Executor 2
  overlays/fills render, volume is no longer a uniform row-count block, and
  executor table/filter align.
- Artifact check: `workspace/research/gridsim/bot_8/` contains
  `config.toml`, `bot_8.html`, `bot_8.db`, `bot_8.json`, and `playwright/`.
- DB check on copied `bot_8.db` succeeded; it is a full copy of
  `workspace/research/gridsim/gridsim.db` for inspection and includes prior
  research runs.
- `git diff --check` produced only line-ending warnings.
- `uv run python -m py_compile research\gridsim\sweep.py research\gridsim\sweeprun.py research\gridsim\sweeps.py research\gridsim\botmanager.py` passed.
- `bash ./gridsim.sh sweeprun run 1 1` passed after cleanup and wrote
  `workspace/research/gridsim/sweepruns/sr_1_1/` artifacts; timing was about
  `2.28s` in the first successful run.
- `bash ./gridsim.sh sweep run 1 --workers 8` passed with `12` complete
  sweepruns in `5.002795s` total. Per-sweeprun timings were about `2.05s` to
  `2.69s`. `sr_1_3` produced `net_pnl=44.41397876`,
  `net_profit_pct=0.44413979`, `apr_pct=1.83696655`.
- Opened `workspace/research/gridsim/sweepruns/sr_1_3/sr_1_3.html`.

## Next Action

- Implement risk-owned same-side entry cooldown after `lower_bound` losses,
  starting around 12h, then rerun six-regime Sweep 1 to replace the current
  completed-botrun approximation with simulator evidence.
- Later: wrap the manager/sweep summary calls from a local TUI.
