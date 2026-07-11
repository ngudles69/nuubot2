# Sweep Results DB

Sweep summaries are stored in `workspace/research/gridsim/sweeps.db`.

Use `./sweepsdb.sh` for an interactive SQLite shell:

```bash
./sweepsdb.sh
```

Use `./sqlite.sh` for one-off column output:

```bash
./sqlite.sh "select count(*) from sweeprun_executor_result;"
```

Run the saved example query script with:

```bash
./sweepsdb.sh ".read workspace/research/gridsim/sweeps/sweep_result_queries.sql"
```

## Tables

`date_range` stores reusable named windows:

```text
date_range_name, start, end, description, source
```

`sweeprun_result` stores one overall/combined summary row per sweeprun.

`sweeprun_executor_result` stores one summary row per sweeprun executor. This
is the main table for slice-and-dice queries.

Run-local sweeprun DBs also contain `botruns`, `positions`, `orders`, and
`fills`. `botruns` is the primary table for lifecycle-level failure analysis.
It includes review columns documented in
[Botrun Analysis](botrun_analysis.md), including `failure_category`,
`failure_reason`, `failure_description`, `wrong_assumption`, and
`what_could_be_done`.

No aggregate cube tables are stored. Queries and external OLAP tools aggregate
from the atomic fact rows.

## Dimensions

First-class dimensions include:

```text
sweep_id, run_no, run_id
date_range_name, date_range_start, date_range_end
symbol, signal_kind, executor_kind, risk_kind
executor_index, executor_name, executor_title
```

Variable config sections are stored as JSON:

```text
signaler_config_json
executor_config_json
risk_config_json
```

Query writers should only extract config fields that exist for the filtered
kind. Example:

```sql
select
  json_extract(executor_config_json, '$.dca.param_1') as dca_param_1,
  net_pnl,
  max_dd
from sweeprun_executor_result
where executor_kind = 'dca';
```

## Example Queries

Primary executor totals by named date range:

```sql
select date_range_name, executor_kind,
       count(*) as rows,
       round(sum(net_pnl), 2) as net_pnl,
       round(max(max_dd), 2) as worst_dd
from sweeprun_executor_result
where sweep_id = 1
  and executor_index = 1
group by date_range_name, executor_kind;
```

Worst drawdown rows:

```sql
select run_id as sweeprun_id,
       executor_index as executor_id,
       date_range_name as datename,
       executor_kind,
       round(net_pnl, 2) as net_pnl,
       round(max_dd, 2) as max_dd
from sweeprun_executor_result
where sweep_id in (1, 2, 5, 21)
  and executor_kind = 'grid'
order by max_dd desc;
```

EMA parameter slice:

```sql
select date_range_name,
       json_extract(signaler_config_json, '$.emacross.ema_fast') as ema_fast,
       json_extract(signaler_config_json, '$.emacross.ema_regime') as ema_regime,
       round(sum(net_pnl), 2) as net_pnl,
       round(max(max_dd), 2) as worst_dd
from sweeprun_executor_result
where sweep_id = 1
  and executor_index = 1
  and signal_kind = 'emacross'
group by date_range_name, ema_fast, ema_regime;
```
