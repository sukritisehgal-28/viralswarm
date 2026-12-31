-- The same limits the pipeline checks before each call: $0.50 a lead and $1 a day.
select 'lead' as what, cast(lead_id as string) as which, sum(cost_usd) as usd from {{ ref('calls') }}
where lead_id is not null group by which having usd > 0.50
union all
select 'day', cast(date(called_at) as string) as which, sum(cost_usd) as usd from {{ ref('calls') }} group by which having usd > 1.00
