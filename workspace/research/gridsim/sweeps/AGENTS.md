# Sweep Notes

This folder holds editable sweep configs such as `s1.config.toml`. Generated
sweeprun folders live under `workspace/research/gridsim/sweepruns/`, and sweep
status/results live in `workspace/research/gridsim/sweeps.db`.

Use named date ranges in sweep configs when possible:

```toml
[[sweep.date_ranges]]
name = "2022-Q2-BTC-BLACK-SWAN-BEAR"
```

`research/gridsim/daterange.py` owns how names resolve to concrete start/end
dates. The sweep result fact tables keep `date_range_name`, `date_range_start`,
and `date_range_end` as first-class columns for query-time slicing across
sweeps, symbols, signalers, and executors.

Use this file as the quick index for all completed or important sweeps. For
each sweep, capture:

- purpose;
- signaler and executor under test;
- parameter variations;
- whether the run is a smoke/baseline test or profitability research;
- best/current result summary;
- comparison baseline for later sweeps.

## Sweep Definition Policy

Create a new sweep when the research dimension changes. Examples: adding a
Hurst exponent filter, adding a momentum filter, changing the signaler family,
adding a regime gate, or introducing a new executor behavior. If the dimension
already belongs to that sweep, updating the values in the existing
`sN.config.toml` and rerunning the same sweep is acceptable.

Standard comparison output should keep both period rows and a rollup row. The
period rows show where a package makes or loses money; the rollup row groups
the same executor/signaler package across all periods so candidates cannot
cherry-pick the window they run in.

## Sweep 1

- Config: `s1.config.toml`.
- Purpose: baseline smoke test for the sweep pipeline and GridSim execution
  path before looking for profitable strategies.
- Strategy shape: simple EMA-cross signaler with a grid bot executor plus a
  mirrored/opposite-side executor.
- This sweep is not a claim that the strategy is profitable. Its job is to
  prove that sweep expansion, generated configs, replay, executor lifecycles,
  report generation, compact DB summaries, and executor-level comparisons work.
- Market scope: BTCUSDT over six selected market-regime quarters:
  Classic bull (`2020-10-01` to `2020-12-31`), Volatile bull
  (`2021-01-01` to `2021-03-31`), Modern bull (`2024-01-01` to
  `2024-03-31`), Crash quarter (`2021-04-01` to `2021-06-30`),
  Black swan bear (`2022-04-01` to `2022-06-30`), and Recent bear
  (`2025-10-01` to `2025-12-31`).
- Parameters: `ema_fast = 7, 9, 11`; `ema_regime = 100, 200`; six date
  windows.
- Next rerun expands to 36 generated runs: six date ranges times three
  `ema_fast` values times two `ema_regime` values.
- Historical two-window baseline before the six-regime reconfiguration:
  previous best combined pair was `sr_1_3` / `sr_1_4`, Q1 2025,
  `ema_fast = 9`, `ema_regime = 100/200`, `net_pnl = 44.41397876`,
  `apr_pct = 1.83696655`.
- Historical primary-comparison baseline is Executor 1, not the combined
  opposite-executor result. In the old Q1/Q2 2025 two-window run, best
  Executor 1 pair was `sr_1_3` / `sr_1_4`, Q1 2025, `ema_fast = 9`,
  `ema_regime = 100/200`, `net_pnl = 224.10924304`,
  `apr_pct = 9.26918044`, equity `max_dd = 139.22173474`,
  `max_dd_pct = 1.37151683`, `wins = 8`, `losses = 1`.
- Best old Q2 2025 Executor 1 pair was `sr_1_9` / `sr_1_10`, `ema_fast = 9`,
  `ema_regime = 100/200`, `net_pnl = 88.89660549`,
  `apr_pct = 3.68547282`, equity `max_dd = 149.98914361`,
  `max_dd_pct = 1.49158062`, `wins = 5`, `losses = 1`.
- For executor-side comparisons, use `--executor 1` to compare the primary
  grid executor without the opposite executor.
- Learning from the temporary `sigdir_pct = 2` rerun: the opposite/mirror
  Executor 2 is research-only evidence, not a candidate production executor.
  Across the rerun it reduced aggregate net PnL and added most losses;
  strategy comparisons should focus on Executor 1 only unless explicitly
  testing mirror behavior.
- Six-regime rerun on 2026-07-09 completed 36/36 runs after preparing missing
  native BTCUSDT `1m` quote catalog months from matching Binance `1m` parquet.
  Executor 1 is the only candidate scope: aggregate Executor 1 net PnL was
  `2401.53`, average drawdown `264.35`, worst drawdown `449.80`, and
  wins/losses `387/117`. Combined results were poor because Executor 2 lost
  `-8539.75`, pulling combined net PnL to `-6138.22`.
- Six-regime Executor 1 totals by window: Classic bull `746.68`, Volatile bull
  `-256.69`, Modern bull `340.52`, Crash quarter `386.74`,
  Black swan bear `620.86`, Recent bear `563.42`. The broad weak spot is
  Volatile bull; other windows are positive in aggregate despite several weak
  parameter rows.
- Best per-window Executor 1 rows: Classic bull `sr_1_6` (`11/21`,
  `ema_regime = 200`, `net_pnl = 292.59`), Volatile bull `sr_1_10` (`9/21`,
  `200`, `205.06`), Modern bull `sr_1_16` (`9/21`, `200`, `156.79`), Crash
  quarter `sr_1_24` (`11/21`, `200`, `283.75`), Black swan bear `sr_1_26`
  (`7/21`, `200`, `210.96`), Recent bear `sr_1_35` (`11/21`, `100`,
  `153.49`; `sr_1_36` with `200` tied on PnL).
- Cross-regime parameter read: `ema_regime = 200` dominates `100`.
  `11/21 + 200` had the highest total Executor 1 PnL (`1109.98`) but a higher
  worst drawdown (`380.63`). `9/21 + 200` was the cleaner robust candidate:
  total PnL `992.31`, average drawdown `220.16`, worst drawdown `267.85`, and
  wins/losses `70/15`.
- Post-run cooldown approximation: the weak spot for `11/21 + 200` is a
  Volatile bull whipsaw cluster where it stopped out and quickly re-entered
  long, adding a second loss. A short same-side cooldown after a `lower_bound`
  loss looks promising. Approximate botrun-sequence replay showed a 12-hour
  cooldown improving `11/21 + 200` total PnL from `1109.98` to `1202.17`,
  average botrun drawdown from `150.78` to `135.41`, and worst botrun drawdown
  from `249.34` to `157.14`. Longer 24h/48h cooldowns begin skipping recovery
  winners and are less attractive. This is not yet a simulator result; add the
  rule and rerun a controlled sweep before treating it as confirmed.
- Future risk rule to add: entry cooldown. Treat a `lower_bound` loss as
  evidence that the EMA-cross continuation context failed, often due to
  reversal or unstable chop. After such a loss, pause same-side entries for
  about `12h` to let the market settle. Keep this scoped to same-side re-entry
  first; opposite signals should only be blocked if a later sweep proves that
  is helpful. The executor should report stop reason, side, timestamp, and PnL;
  risk should own the allow/deny decision for the next executor start.

## Sweep 2

- Config: `s2.config.toml`.
- Purpose: compare the Sweep 1 primary grid executor baseline against the
  first pyramid bot executor, `pbot`.
- Conditions: same BTCUSDT data, date windows, EMA-cross signaler family, and
  signal parameter space as Sweep 1.
- Main difference under test: executor behavior only, grid bot executor versus
  `pbot` executor.
- `opp_executor = false`; this sweep intentionally starts without the
  opposite/mirror executor.
- `pbot` settings: `risk_pct = 0.25`, `stop_loss_pct = 2`,
  `add_r_multiples = [1, 2, 3]`,
  `add_size_multipliers = [1, 1, 1]`,
  `trail_r_multiple = 0.5`.
- `pbot` uses equal-size pyramid units for this sweep. After the first add,
  the shared basket stop must be breakeven-or-better after commission and
  slippage, then it trails by `0.5R` so larger favorable moves lock more
  profit when the basket eventually exits.
- Rerun result on 2026-07-09 after equal-size pyramid and trailing-stop
  changes: 36/36 complete against the same six BTC regime windows as Sweep 1.
  `max_dd` is equity-series drawdown from executable bid/ask quote-time equity
  with modeled taker exit costs, not only botrun-sequence drawdown.
- Aggregate pairwise comparison against Sweep 1 Executor 1 over 36 matched
  parameter/date rows:
  - grid Executor 1 sum `net_pnl = 2401.53`, average `max_dd = 264.35`,
    worst `max_dd = 449.80`;
  - `pbot` sum `net_pnl = -100.96`, average `max_dd = 98.15`, worst
    `max_dd = 184.98`;
  - `pbot` beat grid on profit in 8/36 matched rows and had lower drawdown in
    36/36 matched rows.
- Strongest `pbot` window is Volatile bull (`2021-01-01` to `2021-03-31`):
  `pbot` aggregate `net_pnl = 987.80` versus grid Executor 1 `-256.69`, with
  average `max_dd = 79.79` versus grid `361.51`; it beat grid on profit in
  5/6 matched rows there.
- Current conclusion: Sweep 1 Executor 1 grid baseline still captures far more
  total profit across the broad six-regime set. The equal-size `pbot` baseline
  is materially better at minimizing drawdown, but it under-captures clean
  trend/crash/bear-window profit and is only clearly superior in the volatile
  2021 Q1 bull window.
- Future `pbot` sweeps should vary one family at a time: ATR-based `R`
  (`0.5`, `1.0`, `1.2`, `1.5` ATR), ATR interval (`1h`, `4h`, `1d`), max
  pyramid levels (`5`, `7`), non-uniform add gaps, and size growth such as
  `1.0`, `1.1`, `1.21` while preserving the no-loss-after-`1R` basket stop
  invariant.
- Baseline command for comparison:

```bash
./gridsim.sh sweep summary 1 --executor 1 --limit 12
./gridsim.sh sweep summary 2 --executor 1 --limit 12
```

## Sweep 3

- Config: `s3.config.toml`.
- Purpose: establish the plain one-entry one-exit tradebot baseline under the
  same EMA-cross signaler and same six BTC market-regime windows as Sweeps 1
  and 2.
- Strategy shape: enter once on each EMA-cross signal, set stop at `1R`, set
  target at configured reward multiple, then exit the whole trade on stop,
  target, or run end.
- `R` is ATR-based for this sweep: `one_r = atr_regime * atr_multiple`, where
  `atr_regime` comes from the EMA-cross signaler's regime timeframe ATR.
- Parameters: `ema_fast = 7, 9, 11`; `ema_regime = 100, 200`;
  `atr_multiple = 0.5, 1.0, 1.5, 2.0`; `reward_r_multiple = 1.0, 2.0, 3.0`;
  six date windows. Total planned generated runs: 432.
- `trail_stop = false` for the first baseline. After this baseline is
  measured, create a follow-up sweep that varies trailing-stop loss behavior
  without changing the executor name.
- Current expectation: this normal tradebot may hover around breakeven. Its
  purpose is to become the benchmark executor after optimization, not to prove
  the first parameter grid is profitable.
- Full rerun result on 2026-07-09: 432/432 complete in about 1669 seconds.
  Aggregate totals are not directly comparable to Sweeps 1 and 2 because Sweep
  3 has 12x more parameter rows, but per-row and top-row comparisons are
  useful.
- Best Sweep 3 rows by net profit were all `reward_r_multiple = 3.0` and
  `ema_regime = 200`: `sr_3_258` (`2021-Q2-BTC-CRASH`, `ema_fast = 9`,
  `atr_multiple = 1.0`, `net_pnl = 1472.24`, `max_dd = 339.45`),
  `sr_3_234` (`2021-Q2-BTC-CRASH`, `ema_fast = 7`, `atr_multiple = 1.0`,
  `net_pnl = 1330.63`, `max_dd = 349.22`), and `sr_3_282`
  (`2021-Q2-BTC-CRASH`, `ema_fast = 11`, `atr_multiple = 1.0`,
  `net_pnl = 1231.67`, `max_dd = 426.73`).
- Best Sweep 3 rows by Calmar-style `apr_pct / max_dd_pct` were Classic bull
  rows with `reward_r_multiple = 3.0` and higher ATR multiples: `sr_3_48`,
  `sr_3_45`, and `sr_3_72`, all around `20` Calmar-style ratio.
- Volatile bull comparison: Sweep 1 grid aggregate was weak (`-256.69` total
  PnL, average max DD `361.51`), Sweep 2 pbot was clean (`987.80` total PnL,
  average max DD `79.79`), and Sweep 3 tradebot captured more profit on average
  (`14593.56` total across 72 rows, average `202.69` per row) but with much
  larger average max DD (`467.16`). In this regime, pbot remains the cleaner
  low-drawdown executor while tradebot is the higher-profit/higher-DD executor.
- Saved SQL reports:
  `sweep_top3_compare.sql` ranks top 3 rows by profit and Calmar-style ratio;
  `sweep123_executor_compare.sql` creates a normalized comparison view for
  grid, pbot, and tradebot.

## Sweeps 4-6

- Configs: `s4.config.toml`, `s5.config.toml`, `s6.config.toml`.
- Purpose: five-year validation over full calendar-year windows, `2021`
  through `2025`, to avoid over-reading selected trending/crash quarters.
- Conditions: same BTCUSDT data, same EMA-cross signaler family, and same
  executor parameter families as Sweeps 1-3.
- Sweep 4 is the primary grid executor validation, with `opp_executor = true`
  retained for compatibility but Executor 1 is the candidate comparison scope.
- Sweep 5 is the equal-size `pbot` validation.
- Sweep 6 is the plain ATR R:R `tradebot` validation.
- Full rerun result on 2026-07-09: Sweep 4 completed 30/30 in about 1188
  seconds; Sweep 5 completed 30/30 in about 431 seconds; Sweep 6 completed
  360/360 in about 5675 seconds.
- Saved SQL report: `sweep456_yearly_compare.sql` builds
  `sweep_yearly_executor_metrics` and `sweep_yearly_param_combo` for Sweeps
  `4`, `5`, `6`, and `14`. It ranks packages by whole-period
  `total_profit_worst_dd`, adds a `scale_to_40pct_dd` column using a 4000 USDT
  drawdown ceiling on a 10000 USDT account, and reports
  `scaled_profit_40pct_dd`.
- Best five-year package by whole-period profit over worst observed yearly DD:
  Sweep 6 `tradebot`, `ema_fast = 7`, `ema_regime = 200`,
  `atr_multiple = 1.0`, `reward_r_multiple = 3.0`; total PnL `2055.36`,
  worst yearly PnL `-1037.80`, average yearly DD `600.73`, worst yearly DD
  `1284.58`, `total_profit_worst_dd = 1.60`, `scale_to_40pct_dd = 3.11`,
  scaled profit at 40% DD about `6400.08`, profitable in 4/5 years.
- Best package by executor family over all five years:
  - `tradebot`: same as above, positive total and best scalable ratio, but
    still fails badly in 2022.
  - `pbot`: `ema_fast = 7`, `ema_regime = 100`, total PnL `-10.52`,
    worst yearly PnL `-204.50`, worst yearly DD `263.72`,
    `total_profit_worst_dd = -0.04`, profitable in 2/5 years.
  - `grid`: `ema_fast = 9`, `ema_regime = 200`, total PnL `-154.57`,
    worst yearly PnL `-880.31`, worst yearly DD `915.57`,
    `total_profit_worst_dd = -0.169`, profitable in 2/5 years.
- Year-family totals show why regime classification is needed: tradebot was
  very strong in 2021, positive in 2024, but deeply negative across the 2022
  bear/deleveraging year; grid was strong in 2021 and 2025 but weak from 2022
  through 2024; pbot was positive in 2021-2023 but weak in 2024-2025. Do not
  optimize entries until the year/quarter/event windows are tagged well enough
  to explain these executor-by-regime differences.

## Sweep 14

- Config: `s14.config.toml`.
- Purpose: compare a no-fixed-target `trailing-tradebot` against the Sweep 6
  fixed-target `tradebot` baseline over the same full calendar-year windows
  from `2021` through `2025`.
- Strategy shape: one entry per signal, ATR-based initial stop, no fixed take
  profit, and a `1R` trailing stop. It exits only when that trailing stop is
  reached or at run end.
- Parameters: same EMA-cross signaler grid as Sweep 6 (`ema_fast = 7, 9, 11`;
  `ema_regime = 100, 200`) and `atr_multiple = 0.5, 1.0, 1.5, 2.0`. No RR
  dimension because fixed target is disabled. Total generated runs: `120`.
- Full run result on 2026-07-10: completed 120/120 in about `2206.14`
  seconds with `--workers 8`.
- Best fixed trailing package by `total_pnl / worst_dd`: `EMA 7/21/200`,
  `ATR 2.0`, `1R TSL`; total PnL `1938.88`, average window APR `3.87%`,
  average net profit `3.88%`, worst DD `1230.67` (`11.66%`), profitable years
  `3/5`.
- Direct comparison to the best Sweep 6 fixed-target tradebot package:
  `tradebot` remains ahead on total PnL (`2055.36` vs `1938.88`) and average
  window APR (`4.11%` vs `3.87%`), while `trailing-tradebot` has slightly lower
  worst DD (`1230.67` vs `1284.58`) and worst DD% (`11.66%` vs `12.60%`).
- Year-by-year, trailing was better in `2022` (`-661.41` vs `-1037.80`),
  `2023` (`790.69` vs `189.42`), and `2024` (`1061.09` vs `664.72`), but it
  lagged in `2021` (`835.15` vs `1962.37`) and `2025` (`-86.64` vs `276.64`).
- Current conclusion: `trailing-tradebot` is competitive and reduces the worst
  drawdown slightly, but the current fixed-target `tradebot` remains the
  baseline because it survives more profitable years and earns more over the
  five-year package.

## Sweep 15

- Config: `s15.config.toml`.
- Purpose: fast fixed-package baseline for loss diagnostics and signaler
  experiments before running larger optimization sweeps.
- Package: `tradebot`, `ATR 1.0 RR 1:3`, `EMA Cross 7/21 Regime: EMA 200`,
  `BTCUSDT`, yearly windows `2021` through `2025`.
- Full run result on 2026-07-10: completed 5/5 in about `73.31` seconds with
  `--workers 5`. Individual run timings were about `63.71s`, `69.51s`,
  `69.45s`, `70.60s`, and `73.19s`.
- Standard SQL report:
  `workspace/research/gridsim/sweeps/s15_standard_results.sql`. It returns
  the five period rows plus one `2021-2025` rollup row from fixed
  `sweeprun_executor_result` columns; no JSON extraction is needed.
- Five-year rollup from the standard report: total net profit `2055.36`
  (`20.55%` over the 10000 USDT account), annualized APR `4.11%`, gross
  profit `16055.65`, gross loss `-14000.29`, fees `1031.50`, weighted win rate
  `30.12%`, and worst yearly max drawdown `1284.59` (`12.60%`).
- This sweep is the current fast loop for per-loss diagnostics. New signaler
  filters such as Hurst or momentum should be separate later sweeps, not
  silent edits to Sweep 15.

## Sweep 16

- Config: `s16.config.toml`.
- Purpose: first small and fast `pyramidbot` smoke/result check before widening
  dates or parameters.
- Package: `pyramidbot`, `ATR 1.0`, equal add sizes at `1R`, `2R`, and `3R`,
  `0.5R` trailing, `EMA Cross 7/21 Regime: EMA 200`, `BTCUSDT`,
  `2021-Q1-BTC-VOLATILE-BULL`.
- Run result on 2026-07-11: completed 1/1 in about `9.36` seconds with one
  worker. Result artifacts live under
  `workspace/research/gridsim/sweepruns/sr_16_1/`.
- Period result: `38` botruns, `20` wins, `17` losses, `1` flat, win rate
  `52.63%`, net PnL `38.96`, gross profit `358.29`, gross loss `-319.33`,
  fees `30.62`, net profit `0.39%`, APR `1.58%`, max DD `139.14`
  (`1.39%`).
- The executor did scale in: positions by add level were level 0 = `38`,
  level 1 = `21`, level 2 = `4`, and level 3 = `1`.
- First read: this validates the new executor path and is slightly profitable
  with contained drawdown, but it underperforms the older Sweep 2 `pbot`
  package for the same signal/window (`193.93` PnL, `72.97` DD) and the better
  Sweep 3 tradebot rows for this period. Do not expand this exact package
  blindly; next useful test should vary ATR multiple, lock rule, or add spacing.

## Sweep 7

- Config: `s7.config.toml`.
- Purpose: focused grid responsiveness test. It keeps the current fixed-grid
  candidate signaler (`ema_fast = 9`, `ema_slow = 21`, `ema_regime = 200`) and
  varies grid bounds as ATR multiples instead of fixed percentages.
- Conditions: BTCUSDT full-year windows `2021` through `2025`,
  `executor_kind = "grid"`, `opp_executor = false`, investment `2000`, levels
  `11`, reserve `5%`.
- Parameter grid: `sigdir_atr_multiple = 1, 2, 3` and
  `oppdir_atr_multiple = 1, 2, 3`, for 45 total runs. The original full
  EMA-family expansion would have been 270 runs and was stopped as too slow for
  the first responsiveness test.
- Implementation note: ATR-bound grids still keep `sigdir_pct` and
  `oppdir_pct` as fallback/default config, but when a signal has ATR the runner
  converts `ATR multiple * signal ATR / entry price * 100` into the existing
  percent-based grid executor. If a warmup signal has no ATR, the grid skips
  that signal rather than silently falling back to fixed percentages.
- Full run result on 2026-07-09: Sweep 7 completed 45/45 in about 2728
  seconds. Saved SQL report: `sweep7_atr_grid_compare.sql`, which builds
  `sweep7_grid_metrics` and `sweep7_grid_param_combo`.
- Best ATR-bound package was `sigdir_atr_multiple = 3`,
  `oppdir_atr_multiple = 3`: total PnL `-621.81`, average yearly PnL
  `-124.36`, worst yearly PnL `-551.70`, average DD `722.83`, worst DD
  `889.76`, `total_profit_worst_dd = -0.699`, profitable in 1/5 years.
- Fixed-grid baseline from Sweep 4 for the same signaler (`ema_fast = 9`,
  `ema_regime = 200`) remained better as a five-year package: total PnL
  `-154.57`, average yearly PnL `-30.91`, worst yearly PnL `-880.31`, average
  DD `550.32`, worst DD `915.57`, `total_profit_worst_dd = -0.169`,
  profitable in 2/5 years.
- Year-by-year fixed-vs-best-ATR comparison: 2021 fixed `624.69` PnL /
  `289.88` DD versus ATR `1375.93` / `493.79`; 2022 fixed `-880.31` /
  `915.57` versus ATR `-525.81` / `889.76`; 2023 fixed `-199.90` / `415.11`
  versus ATR `-496.45` / `637.05`; 2024 fixed `-343.98` / `890.98` versus ATR
  `-423.78` / `827.00`; 2025 fixed `644.92` / `240.06` versus ATR `-551.70`
  / `766.53`.
- Current conclusion: ATR bounds are responsive and reduce trade count as the
  multiples widen, but they do not fix the grid across full-year windows. Wider
  opposite-direction bounds helped the worst bear year, and `3/3 ATR` captured
  2021 better, but the same package underperformed fixed percent bounds in
  2023-2025. The next grid work should test regime gating or flat/chop-specific
  windows before expanding ATR-bound grids across the full EMA family.

## Future Sweep Direction

Future sweeps should increasingly test the effectiveness of risk-management
rules: reducing drawdown, bounding worst trade and consecutive losses,
improving payoff/expectancy, and maximizing profit without allowing losses to
become uncontrolled.

Before adding more entry indicators, classify reusable year, quarter, and event
windows by market regime. At minimum track whether a window is trending up,
trending down, flat/choppy, high-volatility, or a black-swan/event window. Use
those regime dimensions to learn each executor family's natural habitat first:
for example, whether tradebot is strongest in directional regimes, grid is
stronger in flatter regimes, and pbot is mainly a drawdown-control structure.
Only after executor-by-regime behavior is clear should signaler and entry
filters be optimized.

Prefer namespaced multi-label tags over many boolean columns for market
classification. Keep numeric measurements in a future `date_range_profile`
style table, and keep reusable labels in a future `date_range_tag` style table.
Useful tag namespaces include `direction:*` for end-vs-start outcome
(`bull`, `bear`, `flat`), `shape:*` for path behavior (`trend_up`,
`trend_down`, `range`, `chop`, `reversal`), `vol:*` for volatility bucket
(`low`, `mid`, `high`, `extreme`), `drawdown:*`, and `event:*` for curated
real-world labels such as `black_swan`, `covid`, `ftx`, `war`, or
`etf_approval`. A period can carry multiple tags, such as
`direction:bear`, `shape:trend_down`, `vol:extreme`, and `event:black_swan`.

Also run controlled signaler/regime sweeps: keep the executor and executor
settings fixed, then vary only the signaler, signal parameters, regime filter,
or market-condition filter. These sweeps answer whether better entries or
better regime gating improve the same executor's profit, drawdown, and loss
profile.

Sweep summaries should support an iterative research loop, not only static
visualization. Agents and LLMs should be able to query previous sweeps, spot
promising parameter regions or failure modes, propose new sweep configs, rerun
those sweeps, and query the new results again. This loop must support custom
signalers, custom executors, and arbitrary parameter combinations.

## Quick Commands

```bash
./gridsim.sh sweep run 1 --workers 8
./gridsim.sh sweep run 2 --workers 8
./gridsim.sh sweep summary 1 --limit 12
./gridsim.sh sweep summary 1 --executor 1 --limit 12
./gridsim.sh sweep summary 2 --executor 1 --limit 12
./gridsim.sh sweep summary --sort apr_pct --limit 20
```

## Simulator Smoke Sweeps

- Sweep 8 is the manual grid January 2021 baseline cloned from Sweep 1 core
  settings.
- Sweep 9 is the matching `simgridbot` January 2021 clone.
- Sweep 10 is the manual grid Q1 2021 baseline cloned from Sweep 1 core
  settings.
- Sweep 11 is the matching `simgridbot` Q1 2021 clone.
- Sweep 12 is the `simpbot` January 2021 smoke cloned from Sweep 2 core
  settings.
- Sweep 13 is the `simtradebot` January 2021 smoke cloned from Sweep 3 core
  settings.

Use these for runner/executor plumbing checks before expanding simulator
sweeps. They are intentionally one-run smoke sweeps, not optimization grids.

Raw SQLite ranking, useful when debugging the DB directly:

```bash
sqlite3 -header -column workspace/research/gridsim/sweeps.db \
  "select run_no, run_id, json_extract(result_json,'$.stats.botruns') as botruns, json_extract(result_json,'$.stats.net_pnl') as net_pnl, json_extract(result_json,'$.stats.net_profit_pct') as net_pct, json_extract(result_json,'$.stats.apr_pct') as apr_pct, json_extract(result_json,'$.timing_seconds') as seconds from sweeprun where sweep_id=1 order by net_pnl desc;"
```

Matched grid-vs-pbot comparison query:

```bash
sqlite3 -header -column workspace/research/gridsim/sweeps.db \
  "select g.run_no as grid_run, p.run_no as pbot_run, g.start, g.ema_fast, g.ema_regime, round(g.net_profit,2) as grid_pnl, round(g.max_dd,2) as grid_dd, round(p.net_profit,2) as pbot_pnl, round(p.max_dd,2) as pbot_dd, round(p.net_profit - g.net_profit,2) as pnl_delta, round(p.max_dd - g.max_dd,2) as dd_delta from sweeprun_executor_summary g join sweeprun_executor_summary p on p.sweep_id=2 and p.executor_index=1 and p.start=g.start and p.end=g.end and p.ema_fast=g.ema_fast and p.ema_slow=g.ema_slow and p.ema_regime=g.ema_regime where g.sweep_id=1 and g.executor_index=1 order by p.net_profit - g.net_profit desc;"
```
