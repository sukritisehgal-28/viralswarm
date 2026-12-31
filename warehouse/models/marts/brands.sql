-- What each brand gets out of it, with live leads and replays apart. Only the last word on each offer counts.
with checked as (
  select lead_id, string(info.brand_id) as brand_id, lax_bool(info.fits) as fits, lax_float64(info.fit) as fit
  from {{ ref('events') }}
  where kind = 'brand checked'
),
offers as (
  select lead_id, string(info.brand_id) as brand_id, lax_int64(info.amount_cents) / 100 as usd, string(info.status) as status
  from {{ ref('events') }}
  where kind = 'offer'
  qualify row_number() over (partition by lead_id, string(info.brand_id) order by event_id desc) = 1
)
select
  if(live, 'live', 'replay') as leads_from,
  brand_id,
  count(*) as leads_checked,
  countif(fits) as leads_that_fit,
  round(avg(fit), 2) as average_fit,
  count(status) as offers_made,
  countif(status = 'below_minimum') as offers_under_the_minimum,
  countif(status = 'chosen') as offers_chosen,
  round(100 * safe_divide(countif(status = 'chosen'), countif(status in ('chosen', 'not_chosen', 'below_minimum')))) as percent_won,
  round(avg(usd)) as average_offer_usd,
  coalesce(sum(if(signed_brand = brand_id, signed_usd, null)), 0) as signed_usd
from checked
left join offers using (lead_id, brand_id)
join {{ ref('leads') }} using (lead_id)
group by leads_from, brand_id
