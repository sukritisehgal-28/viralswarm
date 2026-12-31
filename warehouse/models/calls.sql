-- One row per call to an AI model. A call is told twice, when it is booked and when it is billed. The last word counts.
select
  int64(info.call_id) as call_id,
  lead_id,
  happened_at as called_at,
  string(info.stage) as stage,
  string(info.model) as model,
  lax_string(info.prompt) as prompt_version,
  lax_int64(info.tokens_in) as tokens_in,
  lax_int64(info.tokens_out) as tokens_out,
  lax_float64(info.cost_usd) as cost_usd
from {{ ref('events') }}
where kind = 'model call'
qualify row_number() over (partition by int64(info.call_id) order by event_id desc) = 1
