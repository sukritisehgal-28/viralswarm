-- Live leads: one per story. Replays of past cases have no story.
ALTER TABLE leads ADD COLUMN story_id bigint UNIQUE REFERENCES stories ON DELETE SET NULL;
ALTER TABLE leads ADD COLUMN attempts int NOT NULL DEFAULT 0;
ALTER TABLE leads ADD COLUMN moment jsonb;          -- what the safety check decided, and why

-- A call is written here with its highest possible cost before it is made, then corrected afterwards.
ALTER TABLE llm_calls ADD COLUMN prompt text;       -- short fingerprint of the exact instructions used
ALTER TABLE llm_calls ADD COLUMN result text;
CREATE INDEX ON llm_calls (at);

-- One short-lived container per lead opens the web pages. It may only use the two functions below.
CREATE TABLE page_jobs (
  lead_id      bigint PRIMARY KEY REFERENCES leads ON DELETE CASCADE,
  pass_hash    text NOT NULL UNIQUE,                -- the container is given the pass itself, once
  links        jsonb NOT NULL,
  requested_at timestamptz NOT NULL DEFAULT now(), started_at timestamptz, finished_at timestamptz,
  deadline     timestamptz NOT NULL,
  pages        jsonb
);
CREATE FUNCTION page_job_links(pass text) RETURNS jsonb LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
  UPDATE page_jobs SET started_at = coalesce(started_at, now())
  WHERE pass_hash = encode(sha256(convert_to(pass, 'UTF8')), 'hex') AND finished_at IS NULL AND now() < deadline
  RETURNING links
$$;
CREATE FUNCTION page_job_save(pass text, found jsonb) RETURNS boolean LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
  UPDATE page_jobs SET pages = found, finished_at = now()
  WHERE pass_hash = encode(sha256(convert_to(pass, 'UTF8')), 'hex') AND finished_at IS NULL AND now() < deadline
    AND jsonb_typeof(found) = 'array' AND octet_length(found::text) < 200000
  RETURNING true
$$;
REVOKE ALL ON FUNCTION page_job_links(text), page_job_save(text, jsonb) FROM PUBLIC;

-- What the dashboard may read. The views leave out account hashes and post text.
CREATE VIEW dashboard_videos AS
  SELECT platform, max(url) AS url, count(DISTINCT author_hash) AS people,
         count(DISTINCT author_hash) FILTER (WHERE observed_at > now() - interval '6 hours') AS recent,
         min(observed_at) AS first_seen, max(video_created_at) AS made_at
  FROM signals WHERE kind = 'video_share' AND observed_at > now() - interval '24 hours'
  GROUP BY platform, video_key HAVING count(DISTINCT author_hash) >= 5
  ORDER BY people DESC LIMIT 12;
CREATE VIEW dashboard_totals AS
  SELECT (SELECT count(*) FROM signals WHERE source = 'gdelt' AND observed_at > now() - interval '24 hours'
          AND NOT payload ? 'backfill') AS articles,
         (SELECT count(*) FROM signals WHERE kind = 'video_share' AND observed_at > now() - interval '24 hours') AS shares,
         (SELECT coalesce(sum(posts), 0)::bigint FROM term_counts WHERE source = 'bluesky' AND term = '*'
          AND bucket > now() - interval '24 hours') AS posts,
         (SELECT min(bucket) FROM term_counts WHERE source = 'bluesky' AND term = '*') AS recording_since,
         (SELECT count(*) FROM stories WHERE alarm_at > now() - interval '24 hours') AS alarms,
         (SELECT count(*) FROM stories WHERE passed_at > now() - interval '24 hours') AS passed,
         (SELECT count(*) FROM listener_gaps WHERE gap_to > now() - interval '24 hours') AS gaps;

-- Two groups with the least access that works. The real logins are added to them at start-up (db.py).
DO $$
DECLARE r text;
BEGIN
  FOREACH r IN ARRAY ARRAY['dashboard_reader', 'page_fetcher'] LOOP
    BEGIN
      EXECUTE format('CREATE ROLE %I NOLOGIN', r);
    EXCEPTION WHEN duplicate_object OR unique_violation THEN NULL;    -- roles are shared by every database
    END;
  END LOOP;
END $$;
GRANT USAGE ON SCHEMA public TO dashboard_reader, page_fetcher;
GRANT SELECT ON stories, story_points, score_runs, listener_state, dashboard_videos, dashboard_totals TO dashboard_reader;
GRANT EXECUTE ON FUNCTION page_job_links(text), page_job_save(text, jsonb) TO page_fetcher;
