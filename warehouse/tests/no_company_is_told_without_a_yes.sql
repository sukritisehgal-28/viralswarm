-- A company hears about a moment only after a person approved that exact message.
select sent.lead_id, string(sent.info.company_id) as company_id
from {{ ref('events') }} as sent
left join {{ ref('events') }} as yes
  on yes.lead_id = sent.lead_id and yes.kind = 'pitch' and string(yes.info.status) = 'approved'
  and string(yes.info.company_id) = string(sent.info.company_id) and yes.event_id < sent.event_id
where sent.kind = 'pitch' and string(sent.info.status) = 'sent' and yes.event_id is null
