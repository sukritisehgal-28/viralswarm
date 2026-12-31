-- What a paused lead needs from a person: a contact, a yes to the message, or a yes to the contract.
ALTER TABLE leads ADD COLUMN waiting_for text;
ALTER TABLE leads ADD COLUMN facts jsonb;            -- the proved quotes the writer was given
ALTER TABLE page_jobs ADD COLUMN clean int[];        -- the pages that were read and were not giving orders to an AI
UPDATE leads SET waiting_for = CASE stage WHEN 'draft' THEN 'outreach' ELSE 'contract' END
  WHERE outcome IS NULL AND simulated AND stage IN ('draft', 'choose');

-- The dashboard sees where each lead stands, but no name, address or message. Outcomes are cut before any detail.
CREATE VIEW dashboard_leads AS
  SELECT l.id, coalesce(c.title, l.case_id) AS title, l.simulated, l.stage, l.waiting_for,
         regexp_replace(split_part(l.outcome, ':', 1), ' by .*$', '') AS outcome, l.updated_at,
         (SELECT coalesce(sum(m.cost_usd), 0)::float8 FROM llm_calls m WHERE m.lead_id = l.id) AS cost_usd
  FROM leads l LEFT JOIN clusters c ON c.id = l.cluster_id
  WHERE l.case_id <> 'container test'
  ORDER BY l.waiting_for IS NOT NULL DESC, l.updated_at DESC LIMIT 20;
GRANT SELECT ON dashboard_leads TO dashboard_reader;
