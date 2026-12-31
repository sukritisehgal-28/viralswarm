export type Link = { outlet: string; title: string; url: string };

export type Story = {
  id: number; title: string; first_seen: string; last_seen: string; alarm_at: string | null; passed_at: string | null;
  voices: number; people: number; recent: number; usual: number; score: number; spreading: number; links: Link[];
  points: [string, number, number][];           // time, score, outlets
};

export type Video = { platform: string; url: string; people: number; recent: number; first_seen: string; made_at: string | null };

export type Lead = {
  id: number; title: string; simulated: boolean; stage: string; waiting_for: "contact" | "outreach" | "contract" | null;
  outcome: string | null; updated_at: string; cost_usd: number;
};

export type Snapshot = {
  type: "snapshot"; stories: Story[]; videos: Video[]; leads: Lead[];
  totals: { articles: number; shares: number; posts: number; recording_since: string | null; alarms: number; passed: number; gaps: number };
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
