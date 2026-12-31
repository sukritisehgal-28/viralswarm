"use client";
import { useEffect, useRef, useState } from "react";
import type { Lead, Snapshot, Story, Wait } from "@/lib/types";
import { ago, HOUR, num, until, when } from "@/lib/time";

function useLive() {
  const [data, setData] = useState<Snapshot | null>(null);
  const [connected, setConnected] = useState(false);
  useEffect(() => {
    let ws: WebSocket | null = null, timer = 0, wait = 1000, closed = false;
    const open = () => {
      ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
      ws.onopen = () => { setConnected(true); wait = 1000; };
      ws.onmessage = (e) => setData(JSON.parse(e.data as string) as Snapshot);
      ws.onclose = () => {
        setConnected(false);
        if (closed) return;
        timer = window.setTimeout(open, wait);
        wait = Math.min(wait * 2, 30_000);
      };
    };
    open();
    return () => { closed = true; clearTimeout(timer); ws?.close(); };
  }, []);
  return { data, connected };
}

const state = (s: Story) =>
  s.passed_at ? { key: "passed", mark: "✓", label: "Two sources" }
  : s.alarm_at ? { key: "alarm", mark: "▲", label: "Alarm" }
  : { key: "watching", mark: "○", label: "Watching" };

/** Says why a high score did not raise an alarm. */
const why = (s: Story) =>
  s.alarm_at || s.score < 45 ? ""
  : s.voices < 5 ? `. No alarm: only ${s.voices} outlets`
  : s.spreading < 0.5 ? ". No alarm: in the news, but few headlines say it's going viral"
  : "";

function Spark({ story, now }: { story: Story; now: number }) {
  const W = 120, H = 28, from = now - 24 * HOUR;
  const xy = story.points.map(([t, s]) => [((Date.parse(t) - from) / (24 * HOUR)) * W, H - 2 - (s / 100) * (H - 4)] as const);
  const last = xy.at(-1);
  return (
    <svg className="spark" viewBox={`0 0 ${W} ${H}`} width={W} height={H} role="img" aria-label={`Score over 24 hours, now ${story.score}`}>
      <line x1={0} x2={W} y1={H - 1} y2={H - 1} className="axis" />
      {xy.length > 1 && <polyline points={xy.map((p) => p.map((n) => n.toFixed(1)).join(",")).join(" ")} className="line" />}
      {last && <circle cx={Math.min(last[0], W - 3)} cy={last[1]} r={3} className="dot" />}
    </svg>
  );
}

function Row({ s, now, latest }: { s: Story; now: number; latest: string }) {
  const [open, setOpen] = useState(false);
  const st = state(s), top = s.links[0];
  return (
    <>
      <tr className={s.last_seen === latest ? "" : "faded"}>
        <td><span className={`chip ${st.key}`}><span aria-hidden>{st.mark}</span> <span className="word">{st.label}</span></span></td>
        <td className="title">
          <button onClick={() => setOpen(!open)} aria-expanded={open}>{s.title}</button>
          <small>{s.passed_at ? `Passed the gate ${ago(s.passed_at, now)}` : s.alarm_at ? `Alarm raised ${ago(s.alarm_at, now)}` : `First seen ${ago(s.first_seen, now)}`}{s.last_seen !== latest && ", now quiet"}{why(s)}</small>
        </td>
        <td className="n strong">{s.score}</td>
        <td className="hide"><Spark story={s} now={now} /></td>
        <td className="n">{s.voices}</td>
        <td className="n">{s.people}</td>
      </tr>
      {open && (
        <tr className="more"><td /><td colSpan={5}>
          <p>{s.recent} of these outlets wrote about it in the last 6 hours. On a normal day it gets {s.usual.toFixed(1)}.</p>
          <ul>{(top ? s.links : []).map((l) => (
            <li key={l.url}><a href={l.url} target="_blank" rel="noopener noreferrer">{l.title}</a> <small>{l.outlet}</small></li>
          ))}</ul>
        </td></tr>
      )}
    </>
  );
}

const needs: Record<Wait, string> = {
  contact: "Needs a business contact", outreach: "Message needs your yes", contract: "Contract needs your yes",
  reply: "Waiting for the creator's first answer", offers: "Sealed offers are coming in",
  choice: "The creator is choosing", signature: "The creator is reading the contract",
};
const yours = (w: Wait) => w === "contact" || w === "outreach" || w === "contract";
const working: Record<string, string> = {
  new: "Starting", listen: "Loading signals", score: "Safety check", screen: "Matching brands", match: "Finding the person",
  pages: "Reading news pages", guard: "Reading news pages", identify: "Looking for a contact", contact: "Collecting facts", facts: "Writing the idea",
  check: "Rewriting the idea", draft: "Checking the draft", send: "In the test inbox", "opt-in": "Collecting offers", offer: "Collecting offers", open: "Opening the offers", choose: "Writing the contract",
};

/** A lead is either waiting for a person, finished, or being worked on. */
const where = (l: Lead) =>
  l.waiting_for ? { key: yours(l.waiting_for) ? "alarm" : "watching", mark: yours(l.waiting_for) ? "▲" : "○", text: needs[l.waiting_for] }
  : l.outcome ? { key: /^(signed|in the test inbox)/.test(l.outcome) ? "passed" : "watching",
      mark: /^(signed|in the test inbox)/.test(l.outcome) ? "✓" : "–", text: l.outcome.charAt(0).toUpperCase() + l.outcome.slice(1) }
  : { key: "watching", mark: "○", text: working[l.stage] ?? l.stage };

function Leads({ leads, now }: { leads: Lead[]; now: number }) {
  return (
    <section>
      <h2>Leads</h2>
      <p className="sub">Stories being turned into a deal. Names and messages are not shown here.</p>
      {leads.length === 0 ? <p className="empty">No story has become a lead yet.</p> : (
        <div className="scroll"><table>
          <thead><tr><th className="n">Lead</th><th>Story</th><th>Where it stands</th><th className="n hide">AI cost</th><th className="hide">Last change</th></tr></thead>
          <tbody>{leads.map((l) => {
            const w = where(l), clock = l.waiting_for && l.due_at;
            return (
              <tr key={l.id}>
                <td className="n">{l.id}</td>
                <td className="title">{l.title}{l.simulated && <small>Replay of a past case, simulated</small>}</td>
                <td><span className={`chip wrap ${w.key}`}><span aria-hidden>{w.mark}</span> {w.text}</span>
                  {clock && <small className="under">{l.late ? `You are late. It closes itself, ${until(clock, now)}` : until(clock, now)}</small>}
                  {l.questions > 0 && <small className="under">{l.questions === 1 ? "1 message needs" : `${l.questions} messages need`} a person</small>}</td>
                <td className="n hide">{l.cost_usd >= 0.001 ? `$${l.cost_usd.toFixed(3)}` : l.cost_usd > 0 ? "Under $0.001" : "None"}</td>
                <td className="hide nowrap">{ago(l.updated_at, now)}</td>
              </tr>);
          })}</tbody>
        </table></div>
      )}
    </section>
  );
}

function Tile({ label, value, note }: { label: string; value: string; note?: string }) {
  return <div className="tile"><span>{label}</span><b>{value}</b>{note && <small>{note}</small>}</div>;
}

export function Live() {
  const { data, connected } = useLive();
  const [now, setNow] = useState(() => Date.now());
  const seen = useRef(false);
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(t); }, []);
  if (connected) seen.current = true;

  if (!data) return <p className="empty">{seen.current ? "Connection lost. Trying again." : "Connecting to the recorder."}</p>;
  const { totals: t, run, stories, videos, sources, leads, stopped, alerts } = data;
  const newest = stories.reduce((m, s) => (s.last_seen > m ? s.last_seen : m), "");
  const stale = sources.filter((s) => now - Date.parse(s.updated_at) > (s.source === "gdelt" ? 60 : 25) * 60_000
    && !alerts.some((a) => a.detail.startsWith(`No new data from ${s.source}`)));
  return (
    <>
      <p className={`conn ${connected ? "" : "off"}`} role="status">
        <span aria-hidden>{connected ? "●" : "○"}</span> {connected ? "Live" : "Reconnecting"}
        {run && <>. Stories last scored {ago(run.at, Math.max(now, Date.parse(run.at)))}.</>}
      </p>
      {stopped && <p className="notice">You stopped everything {ago(stopped.at, now)}. No message, model or deadline runs until you start it again. Recording carries on.</p>}
      {stale.length > 0 && <p className="notice">No new data from {stale.map((s) => s.source).join(" and ")} for a while. Scores may be out of date.</p>}
      {alerts.length > 0 && (
        <div className="notice"><b>Needs you</b>
          <ul>{alerts.map((a) => <li key={a.detail + a.opened_at}>{a.detail} <small>{ago(a.opened_at, now)}</small></li>)}</ul>
        </div>)}
      {run && run.baseline_days < 7 && (
        <p className="notice">Learning what a normal week looks like: {run.baseline_days} of 7 days. Alarms stay off until then.</p>
      )}
      <section className="tiles" aria-label="Last 24 hours">
        <Tile label="News articles read" value={num(t.articles)} />
        <Tile label="Bluesky posts read" value={num(t.posts)} />
        <Tile label="Video links shared" value={num(t.shares)} />
        <Tile label="Alarms" value={num(t.alarms)} note="unusual in the news" />
        <Tile label="Passed the gate" value={num(t.passed)} note="two sources, 25 people" />
      </section>
      <section>
        <h2>Stories</h2>
        <p className="sub">Last 24 hours. Select a story to see its headlines.</p>
        {stories.length === 0 ? <p className="empty">Nothing is standing out yet.</p> : (
          <div className="scroll"><table>
            <thead><tr><th><span className="word">Status</span></th><th>Story</th><th className="n">Score</th><th className="hide">24 hours</th><th className="n">Outlets</th><th className="n">Bluesky people</th></tr></thead>
            <tbody>{stories.map((s) => <Row key={s.id} s={s} now={now} latest={newest} />)}</tbody>
          </table></div>
        )}
      </section>
      <Leads leads={leads} now={now} />
      <section>
        <h2>Videos being shared on Bluesky</h2>
        <p className="sub">Shared by at least five separate people in 24 hours. No names are stored.</p>
        {videos.length === 0 ? <p className="empty">No video has reached five people yet.</p> : (
          <div className="scroll"><table>
            <thead><tr><th>Video</th><th className="n">People</th><th className="n">Last 6 hours</th><th className="hide">First shared here</th></tr></thead>
            <tbody>{videos.map((v) => (
              <tr key={v.url}>
                <td className="title"><a href={v.url} target="_blank" rel="noopener noreferrer">{v.url.replace(/^https:\/\/www\./, "")}</a></td>
                <td className="n strong">{v.people}</td><td className="n">{v.recent}</td><td className="hide">{ago(v.first_seen, now)}</td>
              </tr>))}</tbody>
          </table></div>
        )}
      </section>
      <footer>
        {t.recording_since && <>Recording since {when(t.recording_since)} UTC. </>}
        {t.gaps === 0 ? "No gaps in the last 24 hours." : `${t.gaps} recording gap${t.gaps === 1 ? "" : "s"} in the last 24 hours.`}
        {run && <> Last scoring took {(run.took_ms / 1000).toFixed(1)} s and used no AI model.</>}
      </footer>
    </>
  );
}
