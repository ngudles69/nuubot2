drop view if exists sweep7_grid_metrics;
drop view if exists sweep7_grid_param_combo;

create view sweep7_grid_metrics as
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
  case
    when json_extract(executor_config_json, '$.grid.sigdir_atr_multiple') is not null then 'atr_bounds'
    else 'fixed_pct'
  end as package_kind,
  cast(json_extract(signaler_config_json, '$.emacross.ema_fast') as integer) as ema_fast,
  cast(json_extract(signaler_config_json, '$.emacross.ema_slow') as integer) as ema_slow,
  cast(json_extract(signaler_config_json, '$.emacross.ema_regime') as integer) as ema_regime,
  cast(json_extract(executor_config_json, '$.grid.sigdir_pct') as real) as sigdir_pct,
  cast(json_extract(executor_config_json, '$.grid.oppdir_pct') as real) as oppdir_pct,
  cast(json_extract(executor_config_json, '$.grid.sigdir_atr_multiple') as real) as sigdir_atr_multiple,
  cast(json_extract(executor_config_json, '$.grid.oppdir_atr_multiple') as real) as oppdir_atr_multiple,
  net_pnl,
  net_profit_pct,
  max_dd,
  max_dd_pct,
  apr_pct,
  apr_pct / nullif(max_dd_pct, 0) as calmar_ratio,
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
where sweep_id in (4, 7)
  and executor_index = 1
  and executor_kind = 'grid';

create view sweep7_grid_param_combo as
select
  sweep_id,
  package_kind,
  executor_kind,
  ema_fast,
  ema_slow,
  ema_regime,
  sigdir_pct,
  oppdir_pct,
  sigdir_atr_multiple,
  oppdir_atr_multiple,
  count(*) as years,
  round(sum(net_pnl), 8) as total_net_profit,
  round(avg(net_pnl), 8) as avg_year_profit,
  round(min(net_pnl), 8) as worst_year_profit,
  round(max(net_pnl), 8) as best_year_profit,
  round(avg(max_dd), 8) as avg_max_dd,
  round(max(max_dd), 8) as worst_max_dd,
  round(avg(max_dd_pct), 8) as avg_max_dd_pct,
  round(max(max_dd_pct), 8) as worst_max_dd_pct,
  round(avg(calmar_ratio), 8) as avg_calmar_ratio,
  round(sum(net_profit_pct) / nullif(max(max_dd_pct), 0), 8) as combined_calmar_ratio,
  round(avg(net_profit_pct) / nullif(avg(max_dd_pct), 0), 8) as avg_profit_to_avg_dd_ratio,
  round(avg(net_pnl) / nullif(avg(max_dd), 0), 8) as avg_pnl_to_avg_dd_ratio,
  round(sum(net_pnl) / nullif(max(max_dd), 0), 8) as total_pnl_per_worst_dd,
  round(4000.0 / nullif(max(max_dd), 0), 8) as scale_to_40pct_dd,
  round(sum(net_pnl) * (4000.0 / nullif(max(max_dd), 0)), 8) as scaled_profit_at_40pct_dd,
  round(avg(net_pnl) * (4000.0 / nullif(max(max_dd), 0)), 8) as scaled_avg_year_profit_at_40pct_dd,
  round(avg(profit_factor), 8) as avg_profit_factor,
  round(avg(win_pct), 8) as avg_win_pct,
  sum(wins) as wins,
  sum(losses) as losses,
  sum(flats) as flats,
  sum(botruns) as botruns,
  sum(fills) as fills,
  sum(case when net_pnl > 0 then 1 else 0 end) as profitable_years
from sweep7_grid_metrics
group by
  sweep_id,
  package_kind,
  executor_kind,
  ema_fast,
  ema_slow,
  ema_regime,
  sigdir_pct,
  oppdir_pct,
  sigdir_atr_multiple,
  oppdir_atr_multiple;

.print 'Best fixed-percent and ATR-bound grid packages over five yearly windows'
select
  sweep_id as sweep,
  package_kind,
  ema_fast,
  ema_regime,
  sigdir_atr_multiple as sig_atr,
  oppdir_atr_multiple as opp_atr,
  years,
  round(total_net_profit, 2) as total_profit,
  round(avg_year_profit, 2) as avg_year_profit,
  round(worst_year_profit, 2) as worst_year_profit,
  round(avg_max_dd, 2) as avg_dd,
  round(worst_max_dd, 2) as worst_dd,
  round(avg_pnl_to_avg_dd_ratio, 3) as avg_profit_avg_dd,
  round(total_pnl_per_worst_dd, 3) as total_profit_worst_dd,
  round(scale_to_40pct_dd, 2) as scale_to_40pct_dd,
  round(scaled_profit_at_40pct_dd, 2) as scaled_profit_40pct_dd,
  profitable_years,
  wins,
  losses,
  botruns
from sweep7_grid_param_combo
where years = 5
order by total_pnl_per_worst_dd desc, worst_year_profit desc
limit 25;

.print ''
.print 'Best package per grid bound type'
with ranked as (
  select
    *,
    row_number() over (
      partition by package_kind
      order by total_pnl_per_worst_dd desc, worst_year_profit desc
    ) as rank_no
  from sweep7_grid_param_combo
  where years = 5
)
select
  sweep_id as sweep,
  package_kind,
  ema_fast,
  ema_regime,
  sigdir_pct,
  oppdir_pct,
  sigdir_atr_multiple as sig_atr,
  oppdir_atr_multiple as opp_atr,
  round(total_net_profit, 2) as total_profit,
  round(avg_year_profit, 2) as avg_year_profit,
  round(worst_year_profit, 2) as worst_year_profit,
  round(avg_max_dd, 2) as avg_dd,
  round(worst_max_dd, 2) as worst_dd,
  round(avg_pnl_to_avg_dd_ratio, 3) as avg_profit_avg_dd,
  round(total_pnl_per_worst_dd, 3) as total_profit_worst_dd,
  round(scale_to_40pct_dd, 2) as scale_to_40pct_dd,
  round(scaled_profit_at_40pct_dd, 2) as scaled_profit_40pct_dd,
  profitable_years
from ranked
where rank_no = 1
order by total_pnl_per_worst_dd desc;

.print ''
.print 'ATR width matrix averaged across EMA packages'
select
  sigdir_atr_multiple as sig_atr,
  oppdir_atr_multiple as opp_atr,
  count(*) as ema_packages,
  round(avg(total_net_profit), 2) as avg_5yr_profit,
  round(max(total_net_profit), 2) as best_5yr_profit,
  round(avg(worst_year_profit), 2) as avg_worst_year_profit,
  round(avg(worst_max_dd), 2) as avg_worst_dd,
  round(max(total_pnl_per_worst_dd), 3) as best_total_profit_worst_dd,
  round(avg(total_pnl_per_worst_dd), 3) as avg_total_profit_worst_dd,
  round(avg(profitable_years), 2) as avg_profitable_years
from sweep7_grid_param_combo
where sweep_id = 7
  and years = 5
group by sigdir_atr_multiple, oppdir_atr_multiple
order by avg_total_profit_worst_dd desc, avg_worst_year_profit desc;

.print ''
.print 'Best ATR-bound package, year by year'
with best as (
  select
    *,
    row_number() over (
      order by total_pnl_per_worst_dd desc, worst_year_profit desc
    ) as rank_no
  from sweep7_grid_param_combo
  where sweep_id = 7
    and years = 5
)
select
  m.date_range_name as year,
  m.run_id,
  m.ema_fast,
  m.ema_regime,
  m.sigdir_atr_multiple as sig_atr,
  m.oppdir_atr_multiple as opp_atr,
  round(m.net_pnl, 2) as profit,
  round(m.max_dd, 2) as max_dd,
  round(m.net_pnl / nullif(m.max_dd, 0), 3) as profit_dd,
  m.botruns,
  m.wins,
  m.losses
from best b
join sweep7_grid_metrics m
  on m.sweep_id = b.sweep_id
 and m.ema_fast = b.ema_fast
 and m.ema_regime = b.ema_regime
 and m.sigdir_atr_multiple = b.sigdir_atr_multiple
 and m.oppdir_atr_multiple = b.oppdir_atr_multiple
where b.rank_no = 1
order by m.date_range_name;
