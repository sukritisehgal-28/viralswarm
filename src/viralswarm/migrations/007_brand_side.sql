-- Step 7. The brand side: companies that have not signed up hear about a moment once its creator has said yes.
CREATE TABLE prospects (
  id text PRIMARY KEY, name text NOT NULL, profile jsonb NOT NULL, address text NOT NULL,      -- the address goes when they opt out
  status text NOT NULL DEFAULT 'new' CHECK (status IN ('new', 'joined', 'left'))
);

-- One message and one reminder for one company about one moment. Both texts are approved together, before the first is sent.
CREATE TABLE pitches (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, lead_id bigint NOT NULL REFERENCES deals ON DELETE CASCADE,
  prospect_id text NOT NULL REFERENCES prospects, fit numeric NOT NULL, why text NOT NULL,
  subject text NOT NULL, body text NOT NULL, reminder text NOT NULL, content_hash text NOT NULL, approved_hash text,
  status text NOT NULL DEFAULT 'draft' CHECK (status IN (
    'draft', 'approved', 'sent', 'reminded', 'joined', 'declined', 'left', 'no_answer', 'cancelled')),
  created_at timestamptz NOT NULL DEFAULT now(), sent_at timestamptz, reminded_at timestamptz, answered_at timestamptz,
  UNIQUE (lead_id, prospect_id),
  CONSTRAINT pitch_needs_approval CHECK (sent_at IS NULL OR approved_hash IS NOT DISTINCT FROM content_hash)
);
CREATE INDEX ON pitches (status);
CREATE INDEX ON pitches (prospect_id, sent_at);

CREATE FUNCTION record_pitch() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  INSERT INTO events (at, kind, lead_id, data) VALUES (now(), 'pitch', NEW.lead_id,
    jsonb_build_object('company_id', NEW.prospect_id, 'fit', NEW.fit, 'status', NEW.status));
  RETURN NULL;
END $$;
CREATE TRIGGER tell_pitch AFTER INSERT ON pitches FOR EACH ROW EXECUTE FUNCTION record_pitch();
CREATE TRIGGER tell_pitch_moved AFTER UPDATE ON pitches FOR EACH ROW WHEN (OLD.status <> NEW.status) EXECUTE FUNCTION record_pitch();

-- ---------- The private page, now with a third kind of visitor ----------

CREATE OR REPLACE FUNCTION deal_view(pass text) RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
  p deal_passes; d deals; l leads; o offers; told pitches; at_stage text; both_see jsonb;
BEGIN
  SELECT * INTO p FROM deal_passes WHERE pass_hash = encode(sha256(convert_to(pass, 'UTF8')), 'hex') AND now() < ends_at;
  IF NOT FOUND THEN RETURN NULL; END IF;
  SELECT * INTO d FROM deals WHERE lead_id = p.lead_id;
  SELECT * INTO l FROM leads WHERE id = p.lead_id;
  at_stage := CASE WHEN l.outcome IS NOT NULL AND d.stage <> 'signed' THEN 'closed' ELSE d.stage END;
  both_see := jsonb_build_object(
    'party', CASE p.party WHEN 'person' THEN 'person' ELSE 'brand' END,
    'now', now(), 'speed', l.speed, 'stopped', EXISTS (SELECT 1 FROM stopped),
    'messages', (SELECT coalesce(jsonb_agg(jsonb_build_object('id', m.id, 'text', m.data->>'text', 'answer', m.answer) ORDER BY m.id), '[]')
                 FROM deal_moves m WHERE m.lead_id = p.lead_id AND m.party = p.party AND m.kind = 'message'),
    'last', (SELECT jsonb_build_object('id', m.id, 'kind', m.kind, 'done', m.handled_at IS NOT NULL, 'answer', m.answer)
             FROM deal_moves m WHERE m.lead_id = p.lead_id AND m.party = p.party AND m.kind <> 'message' ORDER BY m.id DESC LIMIT 1));

  IF p.party = 'person' THEN
    RETURN both_see || jsonb_build_object(
      'stage', at_stage, 'closed_why', d.closed_why, 'due_at', l.due_at, 'minimum_cents', d.min_price_cents,
      'countered', d.countered, 'more_time', d.more_time,
      'idea', (SELECT jsonb_build_object('brand', b.name, 'hook', c.body->>'hook')
               FROM concepts c JOIN brands b ON b.id = c.brand_id WHERE c.lead_id = p.lead_id LIMIT 1),
      'offers', (SELECT coalesce(jsonb_agg(jsonb_build_object('brand_id', x.brand_id, 'brand', b.name, 'amount_cents', x.amount_cents,
                                                              'terms', x.terms, 'chosen', x.status = 'chosen') ORDER BY b.name), '[]')
                 FROM offers x JOIN brands b ON b.id = x.brand_id
                 WHERE x.lead_id = p.lead_id AND x.status IN ('visible', 'chosen', 'not_chosen')),
      'hidden', (SELECT count(*) FROM offers x WHERE x.lead_id = p.lead_id AND x.status = 'below_minimum'),
      'contract', (SELECT jsonb_build_object('body', c.body, 'hash', c.content_hash, 'signed_as', c.person_signed_as)
                   FROM contracts c WHERE c.lead_id = p.lead_id));
  END IF;

  -- A brand learns about its own offer only. "Not chosen" covers an offer below the minimum too, or it would give the minimum away.
  SELECT * INTO o FROM offers WHERE lead_id = p.lead_id AND brand_id = p.party;
  IF NOT FOUND THEN                                  -- a company that has not signed up: what it is about, never who or which clip
    SELECT * INTO told FROM pitches WHERE lead_id = p.lead_id AND prospect_id = p.party;
    IF NOT FOUND THEN RETURN NULL; END IF;
    RETURN both_see || jsonb_build_object(
      'party', 'company', 'company', (SELECT name FROM prospects WHERE id = p.party),
      'stage', CASE WHEN told.status IN ('left', 'declined') THEN told.status
                    WHEN told.status IN ('sent', 'reminded') AND at_stage = 'offers' THEN 'pitch' ELSE 'over' END,
      'due_at', CASE WHEN at_stage = 'offers' THEN l.due_at END,
      'why', told.why, 'country', l.moment->>'country', 'topics', l.moment->'tags');
  END IF;
  RETURN both_see || jsonb_build_object(
    'stage', CASE WHEN at_stage IN ('joined', 'offers') THEN 'offers' WHEN at_stage IN ('offers_in', 'choice') THEN 'waiting' ELSE 'over' END,
    'due_at', CASE WHEN at_stage = 'offers' THEN l.due_at END,
    'brand', (SELECT name FROM brands WHERE id = p.party),
    'card', jsonb_build_object('title', (SELECT title FROM clusters WHERE id = l.cluster_id), 'country', l.moment->>'country'),
    'offer', jsonb_build_object('amount_cents', o.amount_cents, 'terms', o.terms, 'status', CASE
      WHEN o.status IN ('withdrawn', 'chosen') THEN o.status
      WHEN at_stage IN ('joined', 'offers', 'offers_in', 'choice') THEN 'sealed' ELSE 'not chosen' END),
    'signed', at_stage = 'signed' AND o.status = 'chosen');
END $$;

CREATE OR REPLACE FUNCTION deal_move(pass text, move text, info jsonb) RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
  p deal_passes;
BEGIN
  SELECT * INTO p FROM deal_passes WHERE pass_hash = encode(sha256(convert_to(pass, 'UTF8')), 'hex') AND now() < ends_at;
  IF NOT FOUND THEN RETURN 'unknown'; END IF;
  IF move IS NULL OR info IS NULL OR jsonb_typeof(info) <> 'object' OR octet_length(info::text) > 5000
     OR NOT move = ANY (CASE p.party
       WHEN 'person' THEN ARRAY['join', 'no_thanks', 'choose', 'none', 'counter', 'more_time', 'sign', 'refuse', 'message', 'leave']
       ELSE CASE WHEN EXISTS (SELECT 1 FROM offers o WHERE o.lead_id = p.lead_id AND o.brand_id = p.party)
         THEN ARRAY['offer', 'withdraw', 'message'] ELSE ARRAY['bid', 'not_now', 'never', 'message'] END END) THEN RETURN 'refused'; END IF;
  IF move = 'never' THEN                             -- so does a company's wish to hear nothing more
    IF EXISTS (SELECT 1 FROM pitches c WHERE c.lead_id = p.lead_id AND c.prospect_id = p.party AND c.status = 'left')
       OR EXISTS (SELECT 1 FROM deal_moves m WHERE m.lead_id = p.lead_id AND m.party = p.party AND m.kind = 'never' AND m.handled_at IS NULL)
      THEN RETURN 'ok'; END IF;
  ELSIF move = 'leave' THEN                             -- leaving always works, and pressing it again changes nothing
    IF EXISTS (SELECT 1 FROM deals d WHERE d.lead_id = p.lead_id AND d.closed_why = 'left')
       OR EXISTS (SELECT 1 FROM deal_moves m WHERE m.lead_id = p.lead_id AND m.kind = 'leave' AND m.handled_at IS NULL)
      THEN RETURN 'ok'; END IF;
  ELSE
    IF EXISTS (SELECT 1 FROM stopped) THEN RETURN 'stopped'; END IF;
    IF (SELECT count(*) FROM deal_moves m WHERE m.lead_id = p.lead_id AND m.party = p.party AND m.at > now() - interval '1 hour') >= 40
      THEN RETURN 'too many'; END IF;
  END IF;
  INSERT INTO deal_moves (lead_id, party, kind, data) VALUES (p.lead_id, p.party, move, info);
  RETURN 'ok';
END $$;

-- ---------- What HubSpot gets: companies and deals. Nothing about the creator, and no private limit. ----------

CREATE VIEW crm_out AS
WITH known AS (
  SELECT b.id, b.name, b.profile, 'signed up' AS status FROM brands b
  UNION ALL SELECT p.id, p.name, p.profile, CASE WHEN p.status = 'left' THEN 'do not contact'
      WHEN EXISTS (SELECT 1 FROM pitches c WHERE c.prospect_id = p.id AND c.sent_at IS NOT NULL) THEN 'contacted' ELSE 'not contacted' END
    FROM prospects p WHERE NOT EXISTS (SELECT 1 FROM brands b WHERE b.id = p.id)
), chances AS (
  SELECT o.lead_id, o.brand_id AS company, round(o.amount_cents / 100.0) AS usd, CASE
      WHEN o.status = 'chosen' AND l.outcome = 'signed' THEN 'Signed'
      WHEN l.outcome IS NOT NULL OR o.status IN ('withdrawn', 'below_minimum', 'not_chosen') THEN 'Lost'      -- never says why
      WHEN o.status = 'chosen' THEN 'Chosen' ELSE 'Offer made' END AS stage
    FROM offers o JOIN leads l ON l.id = o.lead_id
  UNION ALL SELECT c.lead_id, c.prospect_id, NULL, CASE WHEN c.status IN ('sent', 'reminded') THEN 'Told about it' ELSE 'Lost' END
    FROM pitches c WHERE c.sent_at IS NOT NULL
      AND NOT EXISTS (SELECT 1 FROM offers o WHERE o.lead_id = c.lead_id AND o.brand_id = c.prospect_id)
)
SELECT 'companies' AS kind, id AS swarm_id, NULL AS company, NULL AS stage, jsonb_strip_nulls(jsonb_build_object(
    'swarm_id', id, 'name', name, 'numberofemployees', profile->>'staff', 'swarm_category', profile->>'category', 'swarm_status', status)) AS properties
  FROM known
UNION ALL
SELECT 'deals', format('%s-%s', c.lead_id, c.company), c.company, c.stage, jsonb_strip_nulls(jsonb_build_object(
    'swarm_id', format('%s-%s', c.lead_id, c.company), 'amount', c.usd::text,
    'dealname', format('%s, moment %s%s', k.name, c.lead_id, CASE WHEN l.simulated THEN ' (demo)' ELSE '' END)))
  FROM chances c JOIN known k ON k.id = c.company JOIN leads l ON l.id = c.lead_id;

-- What HubSpot has already been told, so only changes are sent.
CREATE TABLE crm_rows (
  kind text, swarm_id text, hash text NOT NULL, hubspot_id text NOT NULL, linked boolean NOT NULL DEFAULT false,
  sent_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY (kind, swarm_id)
);
CREATE VIEW crm_waiting AS
  SELECT o.*, md5(coalesce(o.stage, '') || o.properties::text) AS hash FROM crm_out o LEFT JOIN crm_rows r USING (kind, swarm_id)
  WHERE r.hash IS DISTINCT FROM md5(coalesce(o.stage, '') || o.properties::text);

-- The container that holds the HubSpot key can see these three and nothing else.
DO $$
BEGIN
  CREATE ROLE crm_sync NOLOGIN;
EXCEPTION WHEN duplicate_object OR unique_violation THEN NULL;
END $$;
GRANT USAGE ON SCHEMA public TO crm_sync;
GRANT SELECT ON crm_waiting TO crm_sync;
GRANT SELECT, INSERT, UPDATE ON crm_rows TO crm_sync;
