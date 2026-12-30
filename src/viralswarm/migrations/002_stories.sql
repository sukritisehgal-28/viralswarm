-- True for articles worth reading for stories. Must accept everything stories.HINT accepts (tested).
ALTER TABLE signals ADD COLUMN hint boolean GENERATED ALWAYS AS (
  source = 'gdelt' AND body ~* '\m(viral|tik ?tok(er)?|memes?|instagram|influencers?|youtubers?|netizens?|internet|social media)\M'
) STORED;
CREATE INDEX signals_hint ON signals (observed_at) WHERE hint;
CREATE INDEX signals_shares ON signals (observed_at) WHERE kind = 'video_share';

CREATE TABLE stories (
  id         bigint PRIMARY KEY,
  title      text NOT NULL,
  pairs      jsonb NOT NULL,                 -- every word pair that has led this story
  names      text[] NOT NULL,
  keys       text[] NOT NULL,                -- links already counted
  first_seen timestamptz NOT NULL,
  last_seen  timestamptz NOT NULL,
  alarm_at   timestamptz,                    -- unusual in the news
  passed_at  timestamptz,                    -- two sources and enough separate people
  voices     int NOT NULL,                   -- separate news outlets, last 24 hours
  people     int NOT NULL DEFAULT 0,         -- separate Bluesky accounts, last 24 hours
  recent     int NOT NULL,
  usual      real NOT NULL,
  score      int NOT NULL,
  spreading  real NOT NULL,
  links      jsonb NOT NULL DEFAULT '[]'
);
CREATE INDEX ON stories (last_seen);

CREATE TABLE story_points (
  story_id bigint REFERENCES stories ON DELETE CASCADE, at timestamptz,
  voices int NOT NULL, people int NOT NULL, score int NOT NULL,
  PRIMARY KEY (story_id, at)
);
CREATE TABLE score_runs (
  at timestamptz PRIMARY KEY, articles int NOT NULL, posts int NOT NULL, stories int NOT NULL,
  alarms int NOT NULL, passed int NOT NULL, baseline_days int NOT NULL, took_ms int NOT NULL
);
