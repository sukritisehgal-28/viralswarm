-- What the AI costs, by day, model and job.
select
  date(called_at) as day,
  model,
  stage,
  count(*) as calls,
  sum(tokens_in) as tokens_in,
  sum(tokens_out) as tokens_out,
  round(sum(cost_usd), 5) as cost_usd,
  round(safe_divide(sum(cost_usd), count(distinct lead_id)), 5) as cost_usd_per_lead
from {{ ref('calls') }}
group by day, model, stage
