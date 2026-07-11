drop view if exists sweep_grid_vs_pbot_comparison;

create view sweep_grid_vs_pbot_comparison as
with grid_rows as (
  select
    sweep_id,
    run_no,
    run_id,
    date_range_name,
    date_range_start,
    date_range_end,
    symbol,
    cast(json_extract(signaler_config_json, '$.emacross.ema_fast') as integer) as ema_fast,
    cast(json_extract(signaler_config_json, '$.emacross.ema_slow') as integer) as ema_slow,
    cast(json_extract(signaler_config_json, '$.emacross.ema_regime') as integer) as ema_regime,
    executor_kind,
    net_pnl,
    net_profit_pct,
    apr_pct,
    max_dd,
    max_dd_pct,
    profit_factor,
    recovery_factor,
    wins,
    losses,
    flats,
    fees,
    botruns,
    fills,
    executor_config_json
  from sweeprun_executor_result
  where sweep_id = 1
    and executor_index = 1
    and executor_kind = 'grid'
),
pbot_rows as (
  select
    sweep_id,
    run_no,
    run_id,
    date_range_name,
    date_range_start,
    date_range_end,
    symbol,
    cast(json_extract(signaler_config_json, '$.emacross.ema_fast') as integer) as ema_fast,
    cast(json_extract(signaler_config_json, '$.emacross.ema_slow') as integer) as ema_slow,
    cast(json_extract(signaler_config_json, '$.emacross.ema_regime') as integer) as ema_regime,
    executor_kind,
    net_pnl,
    net_profit_pct,
    apr_pct,
    max_dd,
    max_dd_pct,
    profit_factor,
    recovery_factor,
    wins,
    losses,
    flats,
    fees,
    botruns,
    fills,
    executor_config_json
  from sweeprun_executor_result
  where sweep_id = 2
    and executor_index = 1
    and executor_kind = 'pbot'
)
select
  g.date_range_name,
  g.date_range_start,
  g.date_range_end,
  g.symbol,
  g.ema_fast,
  g.ema_slow,
  g.ema_regime,
  g.run_id as grid_run_id,
  p.run_id as pbot_run_id,
  g.net_pnl as grid_net_pnl,
  p.net_pnl as pbot_net_pnl,
  p.net_pnl - g.net_pnl as pbot_minus_grid_pnl,
  g.max_dd as grid_max_dd,
  p.max_dd as pbot_max_dd,
  p.max_dd - g.max_dd as pbot_minus_grid_dd,
  g.net_profit_pct as grid_net_profit_pct,
  p.net_profit_pct as pbot_net_profit_pct,
  g.apr_pct as grid_apr_pct,
  p.apr_pct as pbot_apr_pct,
  g.profit_factor as grid_profit_factor,
  p.profit_factor as pbot_profit_factor,
  g.recovery_factor as grid_recovery_factor,
  p.recovery_factor as pbot_recovery_factor,
  g.wins as grid_wins,
  p.wins as pbot_wins,
  g.losses as grid_losses,
  p.losses as pbot_losses,
  g.flats as grid_flats,
  p.flats as pbot_flats,
  g.fees as grid_fees,
  p.fees as pbot_fees,
  g.botruns as grid_botruns,
  p.botruns as pbot_botruns,
  g.fills as grid_fills,
  p.fills as pbot_fills,
  case
    when p.net_pnl > g.net_pnl then 'pbot'
    when p.net_pnl < g.net_pnl then 'grid'
    else 'tie'
  end as profit_winner,
  case
    when p.max_dd < g.max_dd then 'pbot'
    when p.max_dd > g.max_dd then 'grid'
    else 'tie'
  end as drawdown_winner,
  case
    when p.net_pnl > g.net_pnl and p.max_dd <= g.max_dd then 'pbot'
    when g.net_pnl > p.net_pnl and g.max_dd <= p.max_dd then 'grid'
    else 'mixed'
  end as profit_and_dd_winner,
  g.net_pnl / nullif(g.max_dd, 0) as grid_pnl_per_dd,
  p.net_pnl / nullif(p.max_dd, 0) as pbot_pnl_per_dd,
  g.executor_config_json as grid_config_json,
  p.executor_config_json as pbot_config_json
from grid_rows g
join pbot_rows p
  on p.date_range_name = g.date_range_name
 and p.symbol = g.symbol
 and p.ema_fast = g.ema_fast
 and p.ema_slow = g.ema_slow
 and p.ema_regime = g.ema_regime;

select
  date_range_name,
  count(*) as matched_rows,
  round(sum(grid_net_pnl), 2) as grid_net_pnl,
  round(sum(pbot_net_pnl), 2) as pbot_net_pnl,
  round(sum(pbot_minus_grid_pnl), 2) as pbot_minus_grid_pnl,
  round(avg(grid_max_dd), 2) as grid_avg_max_dd,
  round(avg(pbot_max_dd), 2) as pbot_avg_max_dd,
  round(max(grid_max_dd), 2) as grid_worst_max_dd,
  round(max(pbot_max_dd), 2) as pbot_worst_max_dd,
  sum(case when profit_winner = 'pbot' then 1 else 0 end) as pbot_profit_wins,
  sum(case when drawdown_winner = 'pbot' then 1 else 0 end) as pbot_dd_wins,
  sum(case when profit_and_dd_winner = 'pbot' then 1 else 0 end) as pbot_profit_and_dd_wins
from sweep_grid_vs_pbot_comparison
group by date_range_name
order by date_range_start;

select
  count(*) as matched_rows,
  round(sum(grid_net_pnl), 2) as grid_net_pnl,
  round(sum(pbot_net_pnl), 2) as pbot_net_pnl,
  round(sum(pbot_minus_grid_pnl), 2) as pbot_minus_grid_pnl,
  round(avg(grid_max_dd), 2) as grid_avg_max_dd,
  round(avg(pbot_max_dd), 2) as pbot_avg_max_dd,
  round(max(grid_max_dd), 2) as grid_worst_max_dd,
  round(max(pbot_max_dd), 2) as pbot_worst_max_dd,
  sum(case when profit_winner = 'pbot' then 1 else 0 end) as pbot_profit_wins,
  sum(case when drawdown_winner = 'pbot' then 1 else 0 end) as pbot_dd_wins,
  sum(case when profit_and_dd_winner = 'pbot' then 1 else 0 end) as pbot_profit_and_dd_wins
from sweep_grid_vs_pbot_comparison;

select
  date_range_name,
  ema_fast,
  ema_regime,
  grid_run_id,
  pbot_run_id,
  round(grid_net_pnl, 2) as grid_net_pnl,
  round(pbot_net_pnl, 2) as pbot_net_pnl,
  round(pbot_minus_grid_pnl, 2) as pbot_minus_grid_pnl,
  round(grid_max_dd, 2) as grid_max_dd,
  round(pbot_max_dd, 2) as pbot_max_dd,
  round(pbot_minus_grid_dd, 2) as pbot_minus_grid_dd,
  profit_winner,
  drawdown_winner,
  profit_and_dd_winner
from sweep_grid_vs_pbot_comparison
order by pbot_minus_grid_pnl desc;
