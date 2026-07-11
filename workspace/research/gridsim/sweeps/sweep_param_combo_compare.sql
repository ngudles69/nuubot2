drop view if exists sweep_executor_param_combo;

create view sweep_executor_param_combo as
with base as (
  select
    sweep_id,
    run_id,
    date_range_name,
    date_range_start,
    date_range_end,
    executor_kind,
    cast(json_extract(signaler_config_json, '$.emacross.ema_fast') as integer) as ema_fast,
    cast(json_extract(signaler_config_json, '$.emacross.ema_slow') as integer) as ema_slow,
    cast(json_extract(signaler_config_json, '$.emacross.ema_regime') as integer) as ema_regime,
    json_extract(executor_config_json, '$.tradebot.atr_multiple') as atr_multiple,
    json_extract(executor_config_json, '$.tradebot.reward_r_multiple') as reward_r_multiple,
    json_extract(executor_config_json, '$.tradebot.trail_stop') as tradebot_trail_stop,
    json_extract(executor_config_json, '$.pbot.trail_r_multiple') as pbot_trail_r_multiple,
    net_pnl,
    net_profit_pct,
    max_dd,
    max_dd_pct,
    apr_pct,
    apr_pct / nullif(max_dd_pct, 0) as calmar_ratio,
    profit_factor,
    win_pct,
    wins,
    losses,
    botruns
  from sweeprun_executor_result
  where sweep_id in (1, 2, 3)
    and executor_index = 1
)
select
  sweep_id,
  executor_kind,
  ema_fast,
  ema_slow,
  ema_regime,
  atr_multiple,
  reward_r_multiple,
  tradebot_trail_stop,
  pbot_trail_r_multiple,
  count(*) as windows,
  round(sum(net_pnl), 8) as total_net_profit,
  round(avg(net_pnl), 8) as avg_net_profit,
  round(sum(net_profit_pct), 8) as total_net_profit_pct,
  round(avg(apr_pct), 8) as avg_apr_pct,
  round(avg(max_dd), 8) as avg_max_dd,
  round(avg(case when max_dd > 0 then max_dd end), 8) as avg_worst_dd,
  round(max(max_dd), 8) as worst_max_dd,
  round(min(net_pnl), 8) as worst_window_net_profit,
  round(max(net_pnl), 8) as best_window_net_profit,
  round(avg(max_dd_pct), 8) as avg_max_dd_pct,
  round(max(max_dd_pct), 8) as worst_max_dd_pct,
  round(avg(calmar_ratio), 8) as avg_calmar_ratio,
  round(sum(net_profit_pct) / nullif(max(max_dd_pct), 0), 8) as combined_calmar_ratio,
  round(avg(net_profit_pct) / nullif(avg(max_dd_pct), 0), 8) as avg_profit_to_avg_dd_ratio,
  round(avg(net_pnl) / nullif(avg(max_dd), 0), 8) as avg_pnl_to_avg_dd_ratio,
  round(sum(net_pnl) / nullif(max(max_dd), 0), 8) as total_pnl_per_worst_dd,
  round(avg(profit_factor), 8) as avg_profit_factor,
  round(avg(win_pct), 8) as avg_win_pct,
  sum(wins) as wins,
  sum(losses) as losses,
  sum(botruns) as botruns,
  sum(case when net_pnl > 0 then 1 else 0 end) as profitable_windows
from base
group by
  sweep_id,
  executor_kind,
  ema_fast,
  ema_slow,
  ema_regime,
  atr_multiple,
  reward_r_multiple,
  tradebot_trail_stop,
  pbot_trail_r_multiple;

select
  sweep_id as sweep,
  executor_kind,
  ema_fast,
  ema_regime,
  atr_multiple,
  reward_r_multiple,
  windows,
  round(total_net_profit, 2) as total_net_profit,
  round(avg_net_profit, 2) as avg_net_profit,
  round(worst_max_dd, 2) as worst_max_dd,
  round(avg_max_dd, 2) as avg_max_dd,
  round(worst_window_net_profit, 2) as worst_window_profit,
  round(combined_calmar_ratio, 3) as combined_calmar,
  round(avg_profit_to_avg_dd_ratio, 3) as avg_profit_to_avg_dd,
  round(avg_pnl_to_avg_dd_ratio, 3) as avg_pnl_to_avg_dd,
  round(avg_calmar_ratio, 3) as avg_calmar,
  round(total_pnl_per_worst_dd, 3) as pnl_per_worst_dd,
  round(avg_profit_factor, 3) as avg_profit_factor,
  round(avg_win_pct, 2) as avg_win_pct,
  profitable_windows,
  wins,
  losses,
  botruns
from sweep_executor_param_combo
where windows = 6
order by combined_calmar_ratio desc, total_net_profit desc
limit 25;

select
  sweep_id as sweep,
  executor_kind,
  ema_fast,
  ema_regime,
  atr_multiple,
  reward_r_multiple,
  windows,
  round(total_net_profit, 2) as total_net_profit,
  round(avg_net_profit, 2) as avg_net_profit,
  round(worst_max_dd, 2) as worst_max_dd,
  round(avg_max_dd, 2) as avg_max_dd,
  round(worst_window_net_profit, 2) as worst_window_profit,
  round(combined_calmar_ratio, 3) as combined_calmar,
  round(avg_profit_to_avg_dd_ratio, 3) as avg_profit_to_avg_dd,
  round(avg_pnl_to_avg_dd_ratio, 3) as avg_pnl_to_avg_dd,
  round(avg_calmar_ratio, 3) as avg_calmar,
  round(total_pnl_per_worst_dd, 3) as pnl_per_worst_dd,
  round(avg_profit_factor, 3) as avg_profit_factor,
  round(avg_win_pct, 2) as avg_win_pct,
  profitable_windows,
  wins,
  losses,
  botruns
from sweep_executor_param_combo
where windows = 6
order by avg_calmar_ratio desc, total_net_profit desc
limit 25;

select
  sweep_id as sweep,
  executor_kind,
  ema_fast,
  ema_regime,
  atr_multiple,
  reward_r_multiple,
  windows,
  round(total_net_profit, 2) as total_net_profit,
  round(avg_net_profit, 2) as avg_net_profit,
  round(worst_window_net_profit, 2) as worst_window_profit,
  round(avg_max_dd, 2) as avg_max_dd,
  round(worst_max_dd, 2) as worst_max_dd,
  round(avg_pnl_to_avg_dd_ratio, 3) as avg_pnl_to_avg_dd,
  round(total_pnl_per_worst_dd, 3) as total_pnl_per_worst_dd,
  round(combined_calmar_ratio, 3) as combined_calmar,
  round(avg_calmar_ratio, 3) as avg_calmar,
  profitable_windows,
  wins,
  losses,
  botruns
from sweep_executor_param_combo
where windows = 6
order by avg_pnl_to_avg_dd_ratio desc, worst_window_net_profit desc
limit 25;
