-- Every wait has a deadline. `late_at` is set when the wait is yours and you have been reminded.
ALTER TABLE leads ADD COLUMN due_at timestamptz;
ALTER TABLE leads ADD COLUMN late_at timestamptz;
ALTER TABLE leads ADD COLUMN speed int NOT NULL DEFAULT 1 CHECK (speed BETWEEN 1 AND 3600);   -- demo clock: 1 is real time

CREATE TABLE deals (
  lead_id         bigint PRIMARY KEY REFERENCES leads ON DELETE CASCADE,
  stage           text NOT NULL DEFAULT 'invited' CHECK (stage IN (
    'invited', 'joined', 'offers', 'offers_in', 'choice', 'chosen', 'contract', 'person_signed', 'signed', 'closed')),
  min_price_cents int CHECK (min_price_cents > 0),   -- private: no brand and no model ever sees it
  brand_id        text REFERENCES brands,            -- the one the creator chose
  countered       boolean NOT NULL DEFAULT false,
  more_time       int NOT NULL DEFAULT 0,
  closed_why      text
);

-- One private link per side. Only a fingerprint is stored, so the table is no use to a thief.
CREATE TABLE deal_passes (
  pass_hash text PRIMARY KEY, lead_id bigint NOT NULL REFERENCES deals ON DELETE CASCADE,
  party     text NOT NULL,                           -- 'person', or a brand's id
  ends_at   timestamptz NOT NULL DEFAULT now() + interval '30 days',
  UNIQUE (lead_id, party)
);

-- What someone pressed or wrote on their page. The page can only add rows; the deal desk decides what they do.
CREATE TABLE deal_moves (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, lead_id bigint NOT NULL REFERENCES deals ON DELETE CASCADE,
  party text NOT NULL, kind text NOT NULL, data jsonb NOT NULL, at timestamptz NOT NULL DEFAULT now(),
  handled_at timestamptz, answer text, topic text, needs_person boolean NOT NULL DEFAULT false
);
CREATE INDEX ON deal_moves (lead_id, party, at);
CREATE INDEX ON deal_moves (id) WHERE handled_at IS NULL;

ALTER TABLE offers DROP CONSTRAINT offers_status_check;
ALTER TABLE offers ADD CONSTRAINT offers_status_check
  CHECK (status IN ('sealed', 'withdrawn', 'visible', 'below_minimum', 'chosen', 'not_chosen'));

-- The creator signs one exact text. The database refuses a signed contract whose text is any other.
ALTER TABLE contracts ADD COLUMN person_signed_as text, ADD COLUMN person_signed_hash text;
ALTER TABLE contracts ADD CONSTRAINT person_signed_this_text
  CHECK (status <> 'signed' OR person_signed_hash IS NOT DISTINCT FROM content_hash) NOT VALID;   -- older demos had no page

CREATE TABLE do_not_contact (hash text PRIMARY KEY, at timestamptz NOT NULL DEFAULT now());
CREATE TABLE stopped (                               -- the kill switch: a row here stops everything
  only_one boolean PRIMARY KEY DEFAULT true CHECK (only_one), at timestamptz NOT NULL DEFAULT now(), by_whom text NOT NULL
);

-- ---------- The only two things the public page may do ----------

CREATE FUNCTION deal_view(pass text) RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
  p deal_passes; d deals; l leads; o offers; at_stage text; both_see jsonb;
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

CREATE FUNCTION deal_move(pass text, move text, info jsonb) RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
  p deal_passes;
BEGIN
  SELECT * INTO p FROM deal_passes WHERE pass_hash = encode(sha256(convert_to(pass, 'UTF8')), 'hex') AND now() < ends_at;
  IF NOT FOUND THEN RETURN 'unknown'; END IF;
  IF move IS NULL OR info IS NULL OR jsonb_typeof(info) <> 'object' OR octet_length(info::text) > 5000
     OR NOT move = ANY (CASE p.party
       WHEN 'person' THEN ARRAY['join', 'no_thanks', 'choose', 'none', 'counter', 'more_time', 'sign', 'refuse', 'message', 'leave']
       ELSE ARRAY['offer', 'withdraw', 'message'] END) THEN RETURN 'refused'; END IF;
  IF move = 'leave' THEN                             -- leaving always works, and pressing it again changes nothing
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
REVOKE ALL ON FUNCTION deal_view(text), deal_move(text, text, jsonb) FROM PUBLIC;

DO $$
BEGIN
  CREATE ROLE deal_page NOLOGIN;
EXCEPTION WHEN duplicate_object OR unique_violation THEN NULL;    -- roles are shared by every database
END $$;
GRANT USAGE ON SCHEMA public TO deal_page;
GRANT EXECUTE ON FUNCTION deal_view(text), deal_move(text, text, jsonb) TO deal_page;

-- The dashboard also shows deadlines and the kill switch.
CREATE OR REPLACE VIEW dashboard_leads AS
  SELECT l.id, coalesce(c.title, l.case_id) AS title, l.simulated, l.stage, l.waiting_for,
         regexp_replace(split_part(l.outcome, ':', 1), ' by .*$', '') AS outcome, l.updated_at,
         (SELECT coalesce(sum(m.cost_usd), 0)::float8 FROM llm_calls m WHERE m.lead_id = l.id) AS cost_usd,
         l.due_at, l.late_at IS NOT NULL AS late,
         (SELECT count(*) FROM deal_moves m WHERE m.lead_id = l.id AND m.needs_person) AS questions
  FROM leads l LEFT JOIN clusters c ON c.id = l.cluster_id
  WHERE l.case_id <> 'container test'
  ORDER BY l.waiting_for IS NOT NULL DESC, l.updated_at DESC LIMIT 20;
CREATE VIEW dashboard_stopped AS SELECT at FROM stopped;
GRANT SELECT ON dashboard_stopped TO dashboard_reader;
