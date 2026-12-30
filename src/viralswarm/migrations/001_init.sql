-- Raw signals. Author IDs are stored only as salted hashes.
CREATE TABLE signals (
  id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  source        text NOT NULL,
  external_id   text NOT NULL,
  kind          text NOT NULL CHECK (kind IN ('video_share', 'article')),
  author_hash   text NOT NULL,              -- account for social, outlet domain for news
  body          text NOT NULL DEFAULT '',
  url           text NOT NULL,
  platform      text,
  video_key     text,
  video_created_at timestamptz,             -- decoded from TikTok IDs
  observed_at   timestamptz NOT NULL,
  payload       jsonb NOT NULL DEFAULT '{}',
  UNIQUE (source, external_id)
);
CREATE INDEX ON signals (observed_at);
CREATE INDEX ON signals (platform, video_key) WHERE video_key IS NOT NULL;
CREATE INDEX ON signals (source, author_hash);

-- Distinct authors per hashtag per 10 minutes. Term '*' is the total for that source.
CREATE TABLE term_counts (
  source text, term text, bucket timestamptz, authors int NOT NULL, posts int NOT NULL,
  PRIMARY KEY (source, term, bucket)
);
CREATE INDEX ON term_counts (bucket);

CREATE TABLE trend_snapshots (
  source text, topic text, observed_at timestamptz, name text NOT NULL, post_count int,
  started_at timestamptz, category text, status text,
  PRIMARY KEY (source, topic, observed_at)
);

CREATE TABLE listener_state (
  source text PRIMARY KEY, cursor text NOT NULL, cursor_time timestamptz NOT NULL,
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE listener_gaps (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, source text NOT NULL,
  gap_from timestamptz NOT NULL, gap_to timestamptz NOT NULL, reason text NOT NULL,
  UNIQUE (source, gap_from, gap_to)
);

CREATE TABLE brands (
  id text PRIMARY KEY, name text NOT NULL, profile jsonb NOT NULL
);

CREATE TABLE clusters (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, title text NOT NULL,
  authors int NOT NULL, sources int NOT NULL, score numeric, passed_gate boolean, detail jsonb NOT NULL DEFAULT '{}'
);

CREATE TABLE leads (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  case_id text NOT NULL, cluster_id bigint REFERENCES clusters,
  simulated boolean NOT NULL DEFAULT true,
  stage text NOT NULL DEFAULT 'new', outcome text,
  -- three separate people: who posted it, who is in it, who holds the rights
  uploader jsonb, subject jsonb, rights_holder jsonb,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE matches (
  lead_id bigint REFERENCES leads, brand_id text REFERENCES brands,
  eligible boolean NOT NULL, rule text NOT NULL, fit numeric NOT NULL,
  PRIMARY KEY (lead_id, brand_id)
);
CREATE TABLE contacts (
  lead_id bigint PRIMARY KEY REFERENCES leads, address text NOT NULL, published_at_url text NOT NULL,
  country text NOT NULL, allowed boolean NOT NULL, rule text NOT NULL
);
CREATE TABLE concepts (
  lead_id bigint REFERENCES leads, brand_id text REFERENCES brands, body jsonb NOT NULL,
  PRIMARY KEY (lead_id, brand_id)
);

CREATE TABLE approvals (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, lead_id bigint NOT NULL REFERENCES leads,
  kind text NOT NULL, content_hash text NOT NULL, approved boolean NOT NULL, approver text NOT NULL,
  decided_at timestamptz NOT NULL DEFAULT now(), UNIQUE (lead_id, kind)
);

-- The database itself refuses a sent message that has no approval.
CREATE TABLE messages (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, lead_id bigint NOT NULL REFERENCES leads,
  kind text NOT NULL, recipient text NOT NULL, subject text NOT NULL, body text NOT NULL,
  content_hash text NOT NULL, approval_id bigint REFERENCES approvals, sent_at timestamptz,
  UNIQUE (lead_id, kind),
  CONSTRAINT sent_needs_approval CHECK (sent_at IS NULL OR approval_id IS NOT NULL)
);
-- Step 1 "sends" by writing here. Nothing leaves the machine.
CREATE TABLE outbox (
  message_id bigint PRIMARY KEY REFERENCES messages, delivered_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE offers (
  lead_id bigint REFERENCES leads, brand_id text REFERENCES brands,
  amount_cents int NOT NULL CHECK (amount_cents > 0), terms jsonb NOT NULL,
  status text NOT NULL CHECK (status IN ('visible', 'below_minimum', 'chosen', 'not_chosen')),
  PRIMARY KEY (lead_id, brand_id)
);

CREATE TABLE contracts (
  lead_id bigint PRIMARY KEY REFERENCES leads, brand_id text NOT NULL REFERENCES brands,
  amount_cents int NOT NULL, body text NOT NULL, content_hash text NOT NULL,
  person_signed_at timestamptz, brand_signed_at timestamptz,
  status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'signed', 'declined')),
  CONSTRAINT signed_needs_both CHECK (
    status <> 'signed' OR (person_signed_at IS NOT NULL AND brand_signed_at IS NOT NULL))
);

-- One row per model call. Step 1 has only stubs, which log zero tokens.
CREATE TABLE llm_calls (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, lead_id bigint REFERENCES leads,
  stage text NOT NULL, model text NOT NULL, planned_model text, input_tokens int NOT NULL DEFAULT 0,
  output_tokens int NOT NULL DEFAULT 0, cost_usd numeric NOT NULL DEFAULT 0, at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE audit_log (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, lead_id bigint REFERENCES leads,
  stage text NOT NULL, decision text NOT NULL, detail text NOT NULL DEFAULT '', at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON audit_log (lead_id, id);
