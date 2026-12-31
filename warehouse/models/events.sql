-- One row per thing that happened. Pub/Sub may deliver an event twice, so one copy of each number is kept.
-- A table, not a view: events keep arriving during a run, and every table has to be built from the same ones.
select
  int64(data.id) as event_id,
  timestamp(string(data.at)) as happened_at,
  string(data.kind) as kind,
  lax_int64(data.lead_id) as lead_id,
  data.data as info,
  publish_time as arrived_at
from {{ source('raw', 'events') }}
qualify row_number() over (partition by int64(data.id) order by publish_time desc, message_id desc) = 1
