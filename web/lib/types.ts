export type Link = { outlet: string; title: string; url: string };

export type Story = {
  id: number; title: string; first_seen: string; last_seen: string; alarm_at: string | null; passed_at: string | null;
  voices: number; people: number; recent: number; usual: number; score: number; spreading: number; links: Link[];
  points: [string, number, number][];           // time, score, outlets
};

export type Video = { platform: string; url: string; people: number; recent: number; first_seen: string; made_at: string | null };

/** The first three are yours. The others are the creator's or the brands'. */
export type Wait = "contact" | "outreach" | "contract" | "reply" | "offers" | "choice" | "signature";

export type Lead = {
  id: number; title: string; simulated: boolean; stage: string; waiting_for: Wait | null;
  outcome: string | null; updated_at: string; cost_usd: number; due_at: string | null; late: boolean; questions: number;
};

export type Snapshot = {
  type: "snapshot"; stories: Story[]; videos: Video[]; leads: Lead[];
  totals: { articles: number; shares: number; posts: number; recording_since: string | null; alarms: number; passed: number; gaps: number };
  stopped: { at: string } | null;
  alerts: { detail: string; opened_at: string }[];
  run: { at: string; baseline_days: number; took_ms: number; articles: number } | null;
  sources: { source: string; updated_at: string }[];
};

export type Alarm = { at: string; story: number; title: string; voices: number; score: number; is_case: boolean; urls: string[]; useful: boolean | null };

export type CaseSummary = {
  name: string; title: string; use: "tune" | "test"; start: string; end: string; days: number; articles: number;
  deal: string; deal_note: string; first_article: string; first_alarm: Alarm | null; days_before_deal: number | null; alarms: number;
};

export type ReplayIndex = {
  total: { alarms: number; useful: number; not_useful: number; unjudged: number; days: number; false_per_day: number; labelled_by: string };
  cases: CaseSummary[];
};

export type Replay = Omit<CaseSummary, "alarms"> & {
  alarms: Alarm[];
  frames: [number, number, number, 0 | 1][][];  // one per hour: story, score, outlets, alarmed
  titles: Record<string, string>; case_ids: number[];
};

// ---------- The private page. Each side is sent only what it may know. ----------

export type Terms = { usage_months: number; exclusive: boolean; publish_days: number; idea: string | null };
type Shared = {
  now: string; speed: number; stopped: boolean; due_at: string | null;
  messages: { id: number; text: string; answer: string | null }[];
  last: { id: number; kind: string; done: boolean; answer: string | null } | null;
};
export type PersonView = Shared & {
  party: "person"; stage: "invited" | "joined" | "offers" | "offers_in" | "choice" | "chosen" | "contract" | "person_signed" | "signed" | "closed";
  closed_why: string | null; minimum_cents: number | null; countered: boolean; more_time: number; hidden: number;
  idea: { brand: string; hook: string } | null;
  offers: { brand_id: string; brand: string; amount_cents: number; terms: Terms; chosen: boolean }[];
  contract: { body: string; hash: string; signed_as: string | null } | null;
};
export type BrandView = Shared & {
  party: "brand"; stage: "offers" | "waiting" | "over"; brand: string; signed: boolean;
  card: { title: string | null; country: string | null };
  offer: { amount_cents: number; terms: Terms; status: "sealed" | "withdrawn" | "chosen" | "not chosen" };
};
/** A company that has not signed up. It is never told who the creator is or which clip this is about. */
export type CompanyView = Shared & {
  party: "company"; stage: "pitch" | "declined" | "left" | "over"; company: string; why: string;
  country: string | null; topics: string[] | null;
};
export type DealView = PersonView | BrandView | CompanyView;
