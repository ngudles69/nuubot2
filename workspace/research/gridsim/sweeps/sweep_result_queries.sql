.headers on
.mode column

.print ''
.print 'Executor 1 totals by named date range'
select
  date_range_name,
  executor_kind,
  count(*) as rows,
  round(sum(net_pnl), 2) as net_pnl,
  round(max(max_dd), 2) as worst_dd,
  round(avg(max_dd), 2) as avg_dd,
  sum(wins) as wins,
  sum(losses) as losses
from sweeprun_executor_result
where sweep_id = 1
  and executor_index = 1
group by date_range_name, executor_kind
order by date_range_name;

.print ''
.print 'Worst drawdown rows for primary executor'
select
  run_id as sweeprun_id,
  executor_index as executor_id,
  date_range_name as datename,
  executor_kind,
  round(net_pnl, 2) as net_pnl,
  round(max_dd, 2) as max_dd,
  wins,
  losses
from sweeprun_executor_result
where sweep_id = 1
  and executor_index = 1
order by max_dd desc
limit 12;

.print ''
.print 'Best primary executor rows by net PnL'
select
  run_id as sweeprun_id,
  date_range_name as datename,
  round(net_pnl, 2) as net_pnl,
  round(max_dd, 2) as max_dd,
  json_extract(signaler_config_json, '$.emacross.ema_fast') as ema_fast,
  json_extract(signaler_config_json, '$.emacross.ema_regime') as ema_regime
from sweeprun_executor_result
where sweep_id = 1
  and executor_index = 1
order by net_pnl desc
limit 12;

.print ''
.print 'Parameter slice example: EMA config from signaler_config_json'
select
  date_range_name,
  json_extract(signaler_config_json, '$.emacross.ema_fast') as ema_fast,
  json_extract(signaler_config_json, '$.emacross.ema_regime') as ema_regime,
  round(sum(net_pnl), 2) as net_pnl,
  round(max(max_dd), 2) as worst_dd
from sweeprun_executor_result
where sweep_id = 1
  and executor_index = 1
  and signal_kind = 'emacross'
group by date_range_name, ema_fast, ema_regime
order by date_range_name, net_pnl desc;
