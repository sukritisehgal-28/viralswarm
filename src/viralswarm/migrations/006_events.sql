-- What happened, written by the database in the same transaction as the change itself, so nothing is lost or made up.
-- The listener sends each row to Pub/Sub, which stores it in BigQuery. Nothing here names a person or holds a private limit.
CREATE TABLE events (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, at timestamptz NOT NULL,
  kind text NOT NULL, lead_id bigint, data jsonb NOT NULL, saved_at timestamptz NOT NULL DEFAULT now(), sent_at timestamptz
);
CREATE INDEX ON events (id) WHERE sent_at IS NULL;

-- Things that need a person. One open row per problem, however often it is seen.
CREATE TABLE alerts (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, key text NOT NULL, kind text NOT NULL, detail text NOT NULL,
  opened_at timestamptz NOT NULL DEFAULT now(), closed_at timestamptz
);
CREATE UNIQUE INDEX ON alerts (key) WHERE closed_at IS NULL;
CREATE VIEW dashboard_alerts AS SELECT detail, opened_at FROM alerts WHERE closed_at IS NULL ORDER BY id LIMIT 20;
GRANT SELECT ON dashboard_alerts TO dashboard_reader;

-- An outcome without its explanation, which can quote a headline or name someone. "closed" keeps its reason: those are fixed words.
CREATE FUNCTION short_outcome(outcome text) RETURNS text LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE WHEN outcome LIKE 'closed: %' THEN outcome ELSE regexp_replace(split_part(outcome, ':', 1), ' by .*$', '') END
$$;

CREATE FUNCTION record_event() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  what text := TG_ARGV[0]; lead bigint; at timestamptz := now(); info jsonb;
BEGIN
  CASE what
    WHEN 'lead opened' THEN lead := NEW.id; at := NEW.created_at;
      info := jsonb_build_object('live', NOT NEW.simulated, 'story_id', NEW.story_id);
    WHEN 'lead moved' THEN lead := NEW.id;           -- `speed` is the demo clock that ran until this moment
      info := jsonb_build_object('stage', NEW.stage, 'waiting_for', NEW.waiting_for, 'late', NEW.late_at IS NOT NULL,
                                 'outcome', short_outcome(NEW.outcome), 'speed', OLD.speed);
    WHEN 'brand checked' THEN lead := NEW.lead_id;
      info := jsonb_build_object('brand_id', NEW.brand_id, 'fits', NEW.eligible, 'fit', NEW.fit);
    WHEN 'decision' THEN lead := NEW.lead_id; at := NEW.decided_at;
      info := jsonb_build_object('about', NEW.kind, 'yes', NEW.approved);
    WHEN 'message sent' THEN lead := NEW.lead_id; at := NEW.sent_at; info := '{}';
    WHEN 'offer' THEN lead := NEW.lead_id;
      info := jsonb_build_object('brand_id', NEW.brand_id, 'amount_cents', NEW.amount_cents, 'status', NEW.status);
    WHEN 'contract signed' THEN lead := NEW.lead_id; at := NEW.brand_signed_at;
      info := jsonb_build_object('brand_id', NEW.brand_id, 'amount_cents', NEW.amount_cents);
    WHEN 'model call' THEN lead := NEW.lead_id; at := NEW.at;      -- told when booked and again when billed; the last one counts
      info := jsonb_build_object('call_id', NEW.id, 'stage', NEW.stage, 'model', NEW.model, 'prompt', NEW.prompt,
                                 'tokens_in', NEW.input_tokens, 'tokens_out', NEW.output_tokens, 'cost_usd', NEW.cost_usd);
    WHEN 'story found' THEN at := NEW.first_seen; info := jsonb_build_object('story_id', NEW.id);
    WHEN 'story alarm', 'story passed' THEN at := CASE what WHEN 'story alarm' THEN NEW.alarm_at ELSE NEW.passed_at END;
      info := jsonb_build_object('story_id', NEW.id, 'outlets', NEW.voices, 'people', NEW.people, 'score', NEW.score);
    WHEN 'scored' THEN at := NEW.at;
      info := jsonb_build_object('articles', NEW.articles, 'shares', NEW.posts, 'stories', NEW.stories, 'took_ms', NEW.took_ms);
    WHEN 'gap' THEN at := NEW.gap_to;
      info := jsonb_build_object('source', NEW.source, 'seconds', round(extract(epoch FROM NEW.gap_to - NEW.gap_from)));
    WHEN 'alert' THEN at := coalesce(NEW.closed_at, NEW.opened_at);
      info := jsonb_build_object('alert_id', NEW.id, 'about', NEW.kind, 'open', NEW.closed_at IS NULL);
  END CASE;
  INSERT INTO events (at, kind, lead_id, data) VALUES (at, what, lead, info);
  RETURN NULL;
END $$;

CREATE TRIGGER tell_opened AFTER INSERT ON leads FOR EACH ROW WHEN (NEW.case_id <> 'container test')
  EXECUTE FUNCTION record_event('lead opened');
CREATE TRIGGER tell_moved AFTER UPDATE ON leads FOR EACH ROW WHEN (NEW.case_id <> 'container test'
  AND (OLD.stage, OLD.waiting_for, OLD.outcome, OLD.late_at, OLD.speed) IS DISTINCT FROM
      (NEW.stage, NEW.waiting_for, NEW.outcome, NEW.late_at, NEW.speed)) EXECUTE FUNCTION record_event('lead moved');
CREATE TRIGGER tell_checked AFTER INSERT ON matches FOR EACH ROW EXECUTE FUNCTION record_event('brand checked');
CREATE TRIGGER tell_decision AFTER INSERT ON approvals FOR EACH ROW EXECUTE FUNCTION record_event('decision');
CREATE TRIGGER tell_sent AFTER UPDATE ON messages FOR EACH ROW WHEN (OLD.sent_at IS NULL AND NEW.sent_at IS NOT NULL)
  EXECUTE FUNCTION record_event('message sent');
CREATE TRIGGER tell_offer AFTER INSERT ON offers FOR EACH ROW EXECUTE FUNCTION record_event('offer');
CREATE TRIGGER tell_offer_changed AFTER UPDATE ON offers FOR EACH ROW
  WHEN ((OLD.amount_cents, OLD.status) IS DISTINCT FROM (NEW.amount_cents, NEW.status)) EXECUTE FUNCTION record_event('offer');
CREATE TRIGGER tell_signed AFTER UPDATE ON contracts FOR EACH ROW WHEN (OLD.status <> 'signed' AND NEW.status = 'signed')
  EXECUTE FUNCTION record_event('contract signed');
CREATE TRIGGER tell_call AFTER INSERT OR UPDATE ON llm_calls FOR EACH ROW WHEN (NEW.model <> 'stub')
  EXECUTE FUNCTION record_event('model call');
CREATE TRIGGER tell_found AFTER INSERT ON stories FOR EACH ROW EXECUTE FUNCTION record_event('story found');
CREATE TRIGGER tell_alarm_new AFTER INSERT ON stories FOR EACH ROW WHEN (NEW.alarm_at IS NOT NULL)
  EXECUTE FUNCTION record_event('story alarm');
CREATE TRIGGER tell_alarm AFTER UPDATE ON stories FOR EACH ROW WHEN (OLD.alarm_at IS NULL AND NEW.alarm_at IS NOT NULL)
  EXECUTE FUNCTION record_event('story alarm');
CREATE TRIGGER tell_passed_new AFTER INSERT ON stories FOR EACH ROW WHEN (NEW.passed_at IS NOT NULL)
  EXECUTE FUNCTION record_event('story passed');
CREATE TRIGGER tell_passed AFTER UPDATE ON stories FOR EACH ROW WHEN (OLD.passed_at IS NULL AND NEW.passed_at IS NOT NULL)
  EXECUTE FUNCTION record_event('story passed');
CREATE TRIGGER tell_scored AFTER INSERT ON score_runs FOR EACH ROW EXECUTE FUNCTION record_event('scored');
CREATE TRIGGER tell_gap AFTER INSERT ON listener_gaps FOR EACH ROW EXECUTE FUNCTION record_event('gap');
CREATE TRIGGER tell_alert AFTER INSERT OR UPDATE ON alerts FOR EACH ROW EXECUTE FUNCTION record_event('alert');

-- What was recorded before this table existed. The demo clock of those leads is not known, so their `speed` is left out.
INSERT INTO events (at, kind, lead_id, data)
SELECT * FROM (
  SELECT created_at AS at, 'lead opened', id, jsonb_build_object('live', NOT simulated, 'story_id', story_id)
    FROM leads WHERE case_id <> 'container test'
  UNION ALL SELECT a.at, 'lead moved', a.lead_id, jsonb_build_object('stage', a.stage)
    FROM audit_log a JOIN leads l ON l.id = a.lead_id WHERE l.case_id <> 'container test'
  UNION ALL SELECT updated_at, 'lead moved', id, jsonb_build_object('stage', stage, 'waiting_for', waiting_for, 'outcome', short_outcome(outcome))
    FROM leads WHERE case_id <> 'container test'
  UNION ALL SELECT l.created_at, 'brand checked', m.lead_id, jsonb_build_object('brand_id', m.brand_id, 'fits', m.eligible, 'fit', m.fit)
    FROM matches m JOIN leads l ON l.id = m.lead_id
  UNION ALL SELECT decided_at, 'decision', lead_id, jsonb_build_object('about', kind, 'yes', approved) FROM approvals
  UNION ALL SELECT sent_at, 'message sent', lead_id, '{}' FROM messages WHERE sent_at IS NOT NULL
  UNION ALL SELECT l.updated_at, 'offer', o.lead_id, jsonb_build_object('brand_id', o.brand_id, 'amount_cents', o.amount_cents, 'status', o.status)
    FROM offers o JOIN leads l ON l.id = o.lead_id
  UNION ALL SELECT brand_signed_at, 'contract signed', lead_id, jsonb_build_object('brand_id', brand_id, 'amount_cents', amount_cents)
    FROM contracts WHERE status = 'signed'
  UNION ALL SELECT at, 'model call', lead_id, jsonb_build_object('call_id', id, 'stage', stage, 'model', model, 'prompt', prompt,
      'tokens_in', input_tokens, 'tokens_out', output_tokens, 'cost_usd', cost_usd) FROM llm_calls WHERE model <> 'stub'
  UNION ALL SELECT first_seen, 'story found', NULL, jsonb_build_object('story_id', id) FROM stories
  UNION ALL SELECT alarm_at, 'story alarm', NULL, jsonb_build_object('story_id', id, 'outlets', voices, 'people', people, 'score', score)
    FROM stories WHERE alarm_at IS NOT NULL
  UNION ALL SELECT passed_at, 'story passed', NULL, jsonb_build_object('story_id', id, 'outlets', voices, 'people', people, 'score', score)
    FROM stories WHERE passed_at IS NOT NULL
  UNION ALL SELECT at, 'scored', NULL, jsonb_build_object('articles', articles, 'shares', posts, 'stories', stories, 'took_ms', took_ms) FROM score_runs
  UNION ALL SELECT gap_to, 'gap', NULL, jsonb_build_object('source', source, 'seconds', round(extract(epoch FROM gap_to - gap_from))) FROM listener_gaps
) past ORDER BY 1;
