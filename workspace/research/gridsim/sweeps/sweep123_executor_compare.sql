drop view if exists sweep_executor_metrics;

create view sweep_executor_metrics as
select
  sweep_id,
  run_no,
  run_id,
  date_range_name,
  date_range_start,
  date_range_end,
  symbol,
  signal_kind,
  executor_kind,
  cast(json_extract(signaler_config_json, '$.emacross.ema_fast') as integer) as ema_fast,
  cast(json_extract(signaler_config_json, '$.emacross.ema_slow') as integer) as ema_slow,
  cast(json_extract(signaler_config_json, '$.emacross.ema_regime') as integer) as ema_regime,
  json_extract(executor_config_json, '$.tradebot.atr_multiple') as atr_multiple,
  json_extract(executor_config_json, '$.tradebot.reward_r_multiple') as reward_r_multiple,
  json_extract(executor_config_json, '$.tradebot.trail_stop') as tradebot_trail_stop,
  json_extract(executor_config_json, '$.pbot.trail_r_multiple') as pbot_trail_r_multiple,
  net_pnl,
  max_dd,
  max_dd_pct,
  apr_pct,
  apr_pct / nullif(max_dd_pct, 0) as calmar_ratio,
  net_pnl / nullif(max_dd, 0) as pnl_per_dd,
  profit_factor,
  recovery_factor,
  win_pct,
  wins,
  losses,
  flats,
  botruns,
  fills,
  fees
from sweeprun_executor_result
where sweep_id in (1, 2, 3)
  and executor_index = 1;

select
  sweep_id as sweep,
  executor_kind,
  count(*) as rows,
  round(sum(net_pnl), 2) as total_net_profit,
  round(avg(net_pnl), 2) as avg_net_profit,
  round(avg(max_dd), 2) as avg_max_dd,
  round(max(max_dd), 2) as worst_max_dd,
  round(avg(calmar_ratio), 3) as avg_calmar_ratio,
  round(max(calmar_ratio), 3) as best_calmar_ratio,
  sum(case when net_pnl > 0 then 1 else 0 end) as profitable_rows
from sweep_executor_metrics
group by sweep_id, executor_kind
order by sweep_id;

select
  date_range_name,
  sweep_id as sweep,
  executor_kind,
  count(*) as rows,
  round(sum(net_pnl), 2) as total_net_profit,
  round(avg(net_pnl), 2) as avg_net_profit,
  round(avg(max_dd), 2) as avg_max_dd,
  round(max(max_dd), 2) as worst_max_dd,
  round(avg(calmar_ratio), 3) as avg_calmar_ratio,
  sum(case when net_pnl > 0 then 1 else 0 end) as profitable_rows
from sweep_executor_metrics
group by date_range_name, sweep_id, executor_kind
order by date_range_start, sweep_id;

select
  date_range_name,
  sweep_id as sweep,
  executor_kind,
  count(*) as rows,
  round(sum(net_pnl), 2) as total_net_profit,
  round(avg(net_pnl), 2) as avg_net_profit,
  round(avg(max_dd), 2) as avg_max_dd,
  round(max(max_dd), 2) as worst_max_dd,
  round(avg(calmar_ratio), 3) as avg_calmar_ratio,
  sum(case when net_pnl > 0 then 1 else 0 end) as profitable_rows
from sweep_executor_metrics
where date_range_name = '2021-Q1-BTC-VOLATILE-BULL'
group by date_range_name, sweep_id, executor_kind
order by sweep_id;

select
  sweep,
  date_range_name,
  executor_kind,
  run_id,
  ema_fast,
  ema_regime,
  atr_multiple,
  reward_r_multiple,
  round(net_pnl, 2) as net_profit,
  round(max_dd, 2) as max_dd,
  round(max_dd_pct, 2) as max_dd_pct,
  round(apr_pct, 2) as apr_pct,
  round(calmar_ratio, 3) as calmar_ratio,
  round(profit_factor, 3) as profit_factor,
  round(win_pct, 2) as win_pct,
  wins,
  losses,
  botruns
from (
  select
    sweep_id as sweep,
    *,
    row_number() over (partition by sweep_id, date_range_name order by net_pnl desc, max_dd asc) as date_rank
  from sweep_executor_metrics
)
where date_rank = 1
order by date_range_start, sweep;
