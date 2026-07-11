# Botrun Analysis

Botrun analysis is the drilldown workflow for understanding why one executor
lifecycle worked or failed. A botrun is one `executor_start` to
`executor_stop` span inside a sweeprun. The goal is to preserve enough evidence
to answer questions such as:

- did the signal assumption fail;
- was the regime wrong for the executor;
- was the stop too tight or the target too far;
- did costs, slippage, or execution mechanics distort the result;
- should the next sweep test a filter, change the signaler, or replace the
  signaler/executor idea.

The focused artifact is a zoomed-in version of the normal GridSim report. It
keeps the same summary cards, chart style, executor table, positions, orders,
and fills, but trims the candle window to the selected botrun plus context
candles before and after it.

## Command

Generate a focused JSON and HTML report:

```bash
uv run python -m research.gridsim.botrun_analysis sr_15_2 1 --context-candles 10
```

Add or update review annotations while generating the report:

```bash
uv run python -m research.gridsim.botrun_analysis sr_15_2 1 \
  --failure-category whipsaw_crossback \
  --failure-subcategory early_signal_failure \
  --set-failure-reason "EMA cross failed to continue" \
  --failure-description "The long EMA crossover entered, but price failed to follow through and stopped out before reaching meaningful positive R." \
  --wrong-assumption "The crossover implied a durable trend change, but the move was not accepted by price." \
  --failure-tags-json '["trend_failed","stop_exit"]' \
  --what-could-be-done "Test a momentum or chop filter before accepting this crossover." \
  --suggested-action "review" \
  --review-confidence 0.55 \
  --reviewed-by codex
```

Outputs are written under:

```text
workspace/research/gridsim/analysis/botruns/<sweeprun_id>/
```

## Storage

Run-local SQLite DBs store botrun review data in `botruns`. The focused JSON
also stores `botrun_annotation`, `standard_failure_categories`, sliced
`signaler_rows`, nearby `signals`, lifecycle `events`, `positions`, `orders`,
`fills`, and the trimmed chart payload.

`positions.trade_failure_reason` is a short mirror of the botrun-level failure
reason for position-table scanning. The primary review record is still the
botrun row because the research question is normally about the executor
lifecycle, not one internal position row.

## Review Columns

`analysis_status`: workflow state. Use values such as `new`, `reviewed`,
`needs_data`, `recheck`, or `ignored`. `reviewed` means the current explanation
is good enough to use in later aggregate analysis.

`failure_category`: broad reusable category. Keep this controlled so SQL can
group failure modes across sweeps. Current categories are:

```text
expected_loss
signal_no_followthrough
whipsaw_crossback
regime_mismatch
low_momentum_chop
stop_too_tight
target_too_far
exit_too_early
exit_too_late
risk_sizing_issue
execution_slippage
fee_drag
data_or_model_issue
wrong_assumption
unknown
```

`failure_subcategory`: short custom refinement inside the broad category. This
can be signaler-specific or executor-specific, for example
`early_signal_failure`, `ema_crossback_within_3_bars`, or
`atr_stop_inside_noise`.

`failure_reason`: short one-line label for table scanning. It should fit in a
result table, for example `EMA cross failed to continue`.

`failure_description`: longer human-readable explanation of what happened.
Write enough detail that the case still makes sense weeks later: what the
setup predicted, what price did, how the bot exited, and which evidence on the
chart supports the classification.

`wrong_assumption`: the failed hypothesis. This is the most important research
field when improving signalers. Example: `The EMA crossover implied a durable
trend change, but the move was not accepted by price.`

`failure_tags_json`: JSON array of small tags for flexible filtering, for
example `["trend_failed","crossback","stop_exit"]`. Keep tags lowercase and
stable. Use tags for optional detail that is too specific for
`failure_category`.

`what_could_be_done`: concrete next experiment or mitigation. Examples:
`Test a momentum filter`, `Require higher-timeframe regime agreement`,
`Widen ATR stop`, or `Skip entries when Hurst indicates chop`.

`suggested_action`: next action bucket. Use values such as `review`,
`new_sweep`, `code_audit`, `ignore_expected_loss`, or `needs_manual_chart`.

`review_confidence`: number from `0.0` to `1.0`. Use lower confidence when the
chart is ambiguous or missing data, and higher confidence when the failure is
obvious from candles, signal rows, and fills.

`reviewed_at`: ISO timestamp for the last review update.

`reviewed_by`: reviewer identity, for example `codex` or a human initials.

## How To Analyze

Start with the trade thesis. For EMA cross, the thesis is usually that the
cross marks a trend change or continuation strong enough to reach the target
before the stop. The review should say whether that thesis failed, not only
that the trade lost money.

Inspect the 10 candles before and after the botrun first. Then inspect the
signal rows and crossover timing. Classify the case as whipsaw when price
crosses back quickly, as no-followthrough when the signal direction stalls
without continuation, as regime mismatch when higher-timeframe context is
against the trade, and as stop/target design when direction was acceptable but
the executor geometry was poor.

Use descriptions to record evidence, not speculation. A good description names
the signal, entry behavior, exit behavior, and relevant market context. Bad
descriptions only restate `lost money`.

Use `what_could_be_done` to drive new sweeps. If many reviewed losses say
`EMA cross failed in chop`, test a chop filter such as Hurst or ADX. If many
say `trend existed but stop was inside normal noise`, test ATR stop width. If
many say `target too far`, test reward multiple or trailing stop behavior. If
the wrong assumption repeats across regimes, replace the signaler rather than
overfitting parameters.

## Query Examples

Review pending botruns:

```sql
select botrun_index, side, reason, pnl, failure_category, failure_reason
from botruns
where coalesce(analysis_status, '') != 'reviewed'
order by pnl asc;
```

Group reviewed failures:

```sql
select failure_category,
       count(*) as botruns,
       round(sum(pnl), 2) as pnl
from botruns
where analysis_status = 'reviewed'
group by failure_category
order by pnl asc;
```

Find repeated failed assumptions:

```sql
select wrong_assumption,
       count(*) as botruns,
       round(sum(pnl), 2) as pnl
from botruns
where analysis_status = 'reviewed'
  and wrong_assumption != ''
group by wrong_assumption
order by botruns desc, pnl asc;
```
