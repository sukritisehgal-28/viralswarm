-- One row per lead: how far it got, how long each part took and what it cost.
-- Hours are on the deal's own clock: a demo that runs at 240 times normal speed counts 240 hours for each real one.
with moves as (
  select
    lead_id, event_id, kind, happened_at,
    lax_string(info.stage) as stage,
    lax_string(info.waiting_for) as waiting_for,
    lax_string(info.outcome) as outcome,
    lax_float64(info.speed) as speed,
    timestamp_diff(happened_at, lag(happened_at) over (partition by lead_id order by event_id), millisecond) / 3600000 as real_hours
  from {{ ref('events') }}
  where kind in ('lead opened', 'lead moved')
),
clock as (
  select
    *,
    -- The oldest leads were recorded before the clock speed was, so their hours stay empty.
    if(kind = 'lead opened', 0, sum(real_hours * speed) over (partition by lead_id order by event_id)) as hours,
    countif(kind = 'lead moved' and speed is null) over (partition by lead_id) as unknown
  from moves
),
journey as (
  select
    lead_id,
    min(happened_at) as opened_at,
    max(happened_at) as last_change_at,
    array_agg(stage ignore nulls order by event_id desc limit 1)[safe_offset(0)] as stage,
    array_agg(outcome ignore nulls order by event_id desc limit 1)[safe_offset(0)] as outcome,
    min(if(unknown = 0 and stage = 'send', hours, null)) as hours_to_send,
    min(if(unknown = 0 and stage = 'opt-in', hours, null)) as hours_to_join,
    min(if(unknown = 0 and stage = 'open', hours, null)) as hours_to_offers,
    min(if(unknown = 0 and stage = 'choose', hours, null)) as hours_to_choice,
    min(if(unknown = 0 and outcome = 'signed', hours, null)) as hours_to_sign,
    logical_or(stage = 'opt-in') as joined,
    logical_or(stage = 'open') as offers_opened,
    logical_or(stage = 'choose') as chosen
  from clock
  group by lead_id
),
facts as (
  select
    lead_id,
    logical_or(kind = 'lead opened' and lax_bool(info.live)) as live,
    max(if(kind = 'lead opened', lax_int64(info.story_id), null)) as story_id,
    countif(kind = 'brand checked' and lax_bool(info.fits)) as brands_that_fit,
    logical_or(kind = 'decision' and string(info.about) = 'outreach' and lax_bool(info.yes)) as message_approved,
    logical_or(kind = 'message sent') as message_sent,
    logical_or(kind = 'decision' and string(info.about) = 'contract' and lax_bool(info.yes)) as contract_approved,
    max(if(kind = 'contract signed', lax_int64(info.amount_cents), null)) / 100 as signed_usd,
    any_value(if(kind = 'contract signed', lax_string(info.brand_id), null)) as signed_brand
  from {{ ref('events') }}
  where lead_id is not null
  group by lead_id
),
spent as (
  select lead_id, sum(cost_usd) as ai_cost_usd, count(*) as ai_calls from {{ ref('calls') }} where lead_id is not null group by lead_id
)
select
  journey.*,
  facts.* except (lead_id, live),
  coalesce(facts.live, false) as live,
  coalesce(journey.outcome = 'signed', false) as signed,
  coalesce(spent.ai_cost_usd, 0) as ai_cost_usd,
  coalesce(spent.ai_calls, 0) as ai_calls
from journey
join facts using (lead_id)
left join spent using (lead_id)
