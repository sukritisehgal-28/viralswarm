-- What came of telling companies that had not signed up yet, with live leads and replays apart.
-- An answer is any button they pressed, a no included. Only a company that made an offer can be chosen.
with pitches as (
  select
    lead_id,
    string(info.company_id) as company_id,
    logical_or(string(info.status) = 'sent') as told,
    logical_or(string(info.status) = 'reminded') as reminded,
    logical_or(string(info.status) = 'joined') as made_offer,
    logical_or(string(info.status) in ('joined', 'declined', 'left')) as answered,
    logical_or(string(info.status) = 'left') as opted_out,
    max(lax_float64(info.fit)) as fit
  from {{ ref('events') }}
  where kind = 'pitch'
  group by lead_id, company_id
),
offers as (
  select lead_id, string(info.brand_id) as company_id, string(info.status) as status, lax_int64(info.amount_cents) / 100 as usd
  from {{ ref('events') }}
  where kind = 'offer'
  qualify row_number() over (partition by lead_id, string(info.brand_id) order by event_id desc) = 1
)
select
  if(live, 'live', 'replay') as leads_from,
  count(distinct lead_id) as leads,
  count(*) as messages_written,
  countif(told) as companies_told,
  countif(told and reminded) as reminded,
  countif(told and answered) as answered,
  countif(told and opted_out) as opted_out,
  countif(told and made_offer) as made_an_offer,
  countif(told and made_offer and status = 'chosen') as chosen,
  countif(told and made_offer and signed_brand = company_id) as signed,
  round(100 * safe_divide(countif(told and answered), countif(told))) as percent_answered,
  round(100 * safe_divide(countif(told and made_offer), countif(told))) as percent_made_an_offer,
  round(avg(fit), 2) as average_fit,
  coalesce(sum(if(told and made_offer and signed_brand = company_id, signed_usd, null)), 0) as signed_usd
from pitches
left join offers using (lead_id, company_id)
join {{ ref('leads') }} using (lead_id)
group by leads_from
