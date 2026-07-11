drop view if exists sweep_yearly_executor_metrics;
drop view if exists sweep_yearly_param_combo;

create view sweep_yearly_executor_metrics as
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
  signaler_name,
  combo_name,
  atr_multiple,
  reward_r_multiple,
  trail_stop,
  trail_r_multiple,
  sigdir_atr_multiple,
  oppdir_atr_multiple,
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
where sweep_id in (4, 5, 6, 14, 15)
  and executor_index = 1;

create view sweep_yearly_param_combo as
select
  sweep_id,
  executor_kind,
  signaler_name,
  combo_name,
  atr_multiple,
  reward_r_multiple,
  trail_stop,
  trail_r_multiple,
  sigdir_atr_multiple,
  oppdir_atr_multiple,
  count(*) as years,
  round(sum(net_pnl), 8) as total_net_profit,
  round(avg(net_pnl), 8) as avg_year_profit,
  round(min(net_pnl), 8) as worst_year_profit,
  round(max(net_pnl), 8) as best_year_profit,
  round(avg(apr_pct), 8) as avg_window_apr_pct,
  round(avg(net_profit_pct), 8) as avg_net_profit_pct,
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
from sweep_yearly_executor_metrics
group by
  sweep_id,
  executor_kind,
  signaler_name,
  combo_name,
  atr_multiple,
  reward_r_multiple,
  trail_stop,
  trail_r_multiple,
  sigdir_atr_multiple,
  oppdir_atr_multiple;

.print 'Best yearly executor+parameter packages across all five years'
select
  sweep_id as sweep,
  executor_kind,
  combo_name,
  atr_multiple,
  reward_r_multiple,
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
  round(combined_calmar_ratio, 3) as combined_calmar,
  profitable_years,
  wins,
  losses,
  botruns
from sweep_yearly_param_combo
where years = 5
order by total_pnl_per_worst_dd desc, worst_year_profit desc
limit 25;

.print ''
.print 'Standard fixed-package comparison'
with ranked as (
  select
    *,
    row_number() over (
      partition by executor_kind
      order by total_pnl_per_worst_dd desc, worst_year_profit desc
    ) as rank_no
  from sweep_yearly_param_combo
  where years = 5
),
best as (
  select *
  from ranked
  where rank_no = 1
)
select
  executor_kind as Executor,
  case
    when executor_kind in ('tradebot', 'trailing-tradebot') then
      combo_name ||
      ', ATR ' || atr_multiple ||
      case
        when executor_kind = 'trailing-tradebot' then ', 1R TSL'
        else ', RR ' || reward_r_multiple
      end
    when executor_kind in ('pbot', 'simpbot') then
      combo_name || ', trail ' || trail_r_multiple || 'R'
    when sigdir_atr_multiple is not null or oppdir_atr_multiple is not null then
      combo_name || ', ATR bounds ' || coalesce(sigdir_atr_multiple, '') || '/' || coalesce(oppdir_atr_multiple, '')
    else
      combo_name
  end as "Best Params",
  profitable_years || '/' || years as "Profit Periods",
  round(total_net_profit, 2) as "Total PnL",
  round(avg_window_apr_pct, 2) as "Avg Window APR%",
  round(avg_net_profit_pct, 2) as "Avg Net Profit%",
  round(worst_max_dd, 2) as "Worse DD",
  round(worst_max_dd_pct, 2) as "Worse DD%"
from best
order by "Total PnL" desc;

.print ''
.print 'Best package per executor family'
with ranked as (
  select
    *,
    row_number() over (
      partition by executor_kind
      order by total_pnl_per_worst_dd desc, worst_year_profit desc
    ) as rank_no
  from sweep_yearly_param_combo
  where years = 5
)
select
  sweep_id as sweep,
  executor_kind,
  combo_name,
  atr_multiple,
  reward_r_multiple,
  round(total_net_profit, 2) as total_profit,
  round(avg_year_profit, 2) as avg_year_profit,
  round(worst_year_profit, 2) as worst_year_profit,
  round(avg_max_dd, 2) as avg_dd,
  round(worst_max_dd, 2) as worst_dd,
  round(avg_pnl_to_avg_dd_ratio, 3) as avg_profit_avg_dd,
  round(total_pnl_per_worst_dd, 3) as total_profit_worst_dd,
  round(scale_to_40pct_dd, 2) as scale_to_40pct_dd,
  round(scaled_profit_at_40pct_dd, 2) as scaled_profit_40pct_dd,
  round(combined_calmar_ratio, 3) as combined_calmar,
  profitable_years
from ranked
where rank_no = 1
order by avg_pnl_to_avg_dd_ratio desc;

.print ''
.print 'Executor-family totals by year'
select
  date_range_name as year,
  executor_kind,
  count(*) as rows,
  round(sum(net_pnl), 2) as total_profit,
  round(avg(net_pnl), 2) as avg_profit,
  round(avg(max_dd), 2) as avg_dd,
  round(max(max_dd), 2) as worst_dd,
  sum(case when net_pnl > 0 then 1 else 0 end) as profitable_rows
from sweep_yearly_executor_metrics
group by date_range_name, executor_kind
order by date_range_name, executor_kind;

.print ''
.print 'Best per-executor package, year by year'
with best as (
  select
    *,
    row_number() over (
      partition by executor_kind
      order by total_pnl_per_worst_dd desc, worst_year_profit desc
    ) as rank_no
  from sweep_yearly_param_combo
  where years = 5
)
select
  m.date_range_name as year,
  m.sweep_id as sweep,
  m.executor_kind,
  m.combo_name,
  m.atr_multiple,
  m.reward_r_multiple,
  round(m.net_pnl, 2) as profit,
  round(m.max_dd, 2) as max_dd,
  round(m.net_pnl / nullif(m.max_dd, 0), 3) as profit_dd,
  m.botruns,
  m.wins,
  m.losses
from best b
join sweep_yearly_executor_metrics m
  on m.sweep_id = b.sweep_id
 and m.executor_kind = b.executor_kind
 and coalesce(m.combo_name, '') = coalesce(b.combo_name, '')
 and coalesce(cast(m.atr_multiple as text), '') = coalesce(cast(b.atr_multiple as text), '')
 and coalesce(cast(m.reward_r_multiple as text), '') = coalesce(cast(b.reward_r_multiple as text), '')
 and coalesce(cast(m.trail_stop as text), '') = coalesce(cast(b.trail_stop as text), '')
 and coalesce(cast(m.trail_r_multiple as text), '') = coalesce(cast(b.trail_r_multiple as text), '')
 and coalesce(cast(m.sigdir_atr_multiple as text), '') = coalesce(cast(b.sigdir_atr_multiple as text), '')
 and coalesce(cast(m.oppdir_atr_multiple as text), '') = coalesce(cast(b.oppdir_atr_multiple as text), '')
where b.rank_no = 1
order by m.date_range_name, m.executor_kind;
