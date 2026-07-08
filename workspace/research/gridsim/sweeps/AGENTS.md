# Sweep Notes

This folder holds editable sweep configs such as `s1.config.toml`. Generated
sweeprun folders live under `workspace/research/gridsim/sweepruns/`, and sweep
status/results live in `workspace/research/gridsim/sweeps.db`.

Use this file as the quick index for all completed or important sweeps. For
each sweep, capture:

- purpose;
- signaler and executor under test;
- parameter variations;
- whether the run is a smoke/baseline test or profitability research;
- best/current result summary;
- comparison baseline for later sweeps.

## Sweep 1

- Config: `s1.config.toml`.
- Purpose: baseline smoke test for the sweep pipeline and GridSim execution
  path before looking for profitable strategies.
- Strategy shape: simple EMA-cross signaler with a grid bot executor plus a
  mirrored/opposite-side executor.
- This sweep is not a claim that the strategy is profitable. Its job is to
  prove that sweep expansion, generated configs, replay, executor lifecycles,
  report generation, compact DB summaries, and executor-level comparisons work.
- Market scope: BTCUSDT over Q1 and Q2 2025.
- Parameters: `ema_fast = 7, 9, 11`; `ema_regime = 100, 200`; two date windows.
- Generated runs: `sr_1_1` through `sr_1_12`.
- Previous best combined pair: `sr_1_3` / `sr_1_4`, Q1 2025,
  `ema_fast = 9`, `ema_regime = 100/200`, `net_pnl = 44.41397876`,
  `apr_pct = 1.83696655`.
- Current primary-comparison baseline is Executor 1, not the combined
  opposite-executor result. After rerunning Sweep 1 on 2026-07-09, best
  Executor 1 pair is `sr_1_3` / `sr_1_4`, Q1 2025, `ema_fast = 9`,
  `ema_regime = 100/200`, `net_pnl = 224.10924304`,
  `apr_pct = 9.26918044`, equity `max_dd = 139.22173474`,
  `max_dd_pct = 1.37151683`, `wins = 8`, `losses = 1`.
- Best Q2 2025 Executor 1 pair is `sr_1_9` / `sr_1_10`, `ema_fast = 9`,
  `ema_regime = 100/200`, `net_pnl = 88.89660549`,
  `apr_pct = 3.68547282`, equity `max_dd = 149.98914361`,
  `max_dd_pct = 1.49158062`, `wins = 5`, `losses = 1`.
- For executor-side comparisons, use `--executor 1` to compare the primary
  grid executor without the opposite executor.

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
  `add_size_multipliers = [0.5, 0.5, 0.25]`,
  `trail_r_multiple = 1`.
- Rerun result on 2026-07-09: 12/12 complete. `max_dd` is equity-series
  drawdown from executable bid/ask quote-time equity with modeled taker exit
  costs, not only botrun-sequence drawdown.
- Best `pbot` run is `sr_2_6`, Q1 2025, `ema_fast = 11`,
  `ema_regime = 200`: `net_pnl = 186.28100901`,
  `apr_pct = 7.70824037`, equity `max_dd = 175.75492479`,
  `max_dd_pct = 1.73173689`, `profit_factor = 2.07016918`,
  `wins = 5`, `losses = 9`, `flats = 10`.
- Aggregate pairwise comparison against Sweep 1 Executor 1 over 12 matched
  parameter/date rows:
  - grid Executor 1 sum `net_pnl = 1069.18`, average `max_dd = 172.46`,
    worst `max_dd = 227.32`;
  - `pbot` sum `net_pnl = 430.88`, average `max_dd = 183.17`,
    worst `max_dd = 245.27`;
  - `pbot` beat grid on profit in 4/12 matched rows and had lower drawdown in
    6/12 matched rows.
- Current conclusion: Sweep 1 Executor 1 grid baseline still beats `pbot` v1
  overall on aggregate profit and aggregate/worst drawdown. `pbot` v1 improved
  after stop-model fixes and is promising in selected Q1 parameter rows, but it
  needs more entry/exit/risk tuning before it is a better baseline.
- Baseline command for comparison:

```bash
./gridsim.sh sweep summary 1 --executor 1 --limit 12
./gridsim.sh sweep summary 2 --executor 1 --limit 12
```

## Future Sweep Direction

Future sweeps should increasingly test the effectiveness of risk-management
rules: reducing drawdown, bounding worst trade and consecutive losses,
improving payoff/expectancy, and maximizing profit without allowing losses to
become uncontrolled.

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
