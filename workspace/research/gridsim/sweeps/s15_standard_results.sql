.headers on
.mode column
.timer on

select
  executor_kind,
  executor_param_name as executor_name,
  signal_kind as signaler_kind,
  signaler_name,
  symbol,
  run_name,
  period,
  round(timing_s, 2) as timing_s,
  round(win_rate_pct, 2) as win_rate_pct,
  round(net_profit, 2) as net_profit,
  round(gross_profit, 2) as gross_profit,
  round(gross_loss, 2) as gross_loss,
  round(fees, 2) as fees,
  round(net_profit_pct, 2) as net_profit_pct,
  round(apr_pct, 2) as apr_pct,
  round(max_dd, 2) as max_dd,
  round(max_dd_pct, 2) as max_dd_pct
from sweep_executor_standard_result
where sweep_id = 15
  and executor_index = 1
order by row_order, period_order;
