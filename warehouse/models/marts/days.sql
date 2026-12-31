-- One row per day: is it recording, what did it find, and what came of it?
select
  date(happened_at) as day,
  countif(kind = 'scored') as score_runs,
  round(avg(if(kind = 'scored', lax_int64(info.took_ms), null)) / 1000, 1) as seconds_per_run,
  round(coalesce(sum(if(kind = 'gap', lax_float64(info.seconds), 0)), 0) / 60, 1) as gap_minutes,
  countif(kind = 'story found') as stories_found,
  countif(kind = 'story alarm') as alarms,
  countif(kind = 'story passed') as passed_the_gate,
  countif(kind = 'lead opened') as leads_opened,
  countif(kind = 'message sent') as messages_sent,
  countif(kind = 'contract signed') as contracts_signed,
  countif(kind = 'alert' and lax_bool(info.open)) as alerts
from {{ ref('events') }}
group by day
