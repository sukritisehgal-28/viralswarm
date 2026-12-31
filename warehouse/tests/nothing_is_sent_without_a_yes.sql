select sent.lead_id
from {{ ref('events') }} as sent
left join {{ ref('events') }} as yes
  on yes.lead_id = sent.lead_id and yes.kind = 'decision' and string(yes.info.about) = 'outreach' and lax_bool(yes.info.yes)
  and yes.event_id < sent.event_id
where sent.kind = 'message sent' and yes.event_id is null
