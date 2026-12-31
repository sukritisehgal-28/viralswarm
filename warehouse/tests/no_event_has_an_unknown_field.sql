-- A new field must be added here on purpose, after asking whether it is private.
select distinct field
from {{ ref('events') }}, unnest(json_keys(info)) as field
where field not in (
  'live', 'story_id', 'stage', 'waiting_for', 'late', 'outcome', 'speed', 'brand_id', 'fits', 'fit', 'about', 'yes',
  'amount_cents', 'status', 'call_id', 'model', 'prompt', 'tokens_in', 'tokens_out', 'cost_usd', 'outlets', 'people',
  'score', 'articles', 'shares', 'stories', 'took_ms', 'source', 'seconds', 'alert_id', 'open', 'company_id')
