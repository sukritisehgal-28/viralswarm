"use client";
import { useEffect, useRef, useState } from "react";
import type { Snapshot, Story } from "@/lib/types";
import { ago, HOUR, num, when } from "@/lib/time";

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
  const { totals: t, run, stories, videos, sources } = data;
  const newest = stories.reduce((m, s) => (s.last_seen > m ? s.last_seen : m), "");
  const stale = sources.filter((s) => now - Date.parse(s.updated_at) > (s.source === "gdelt" ? 60 : 25) * 60_000);
  return (
    <>
      <p className={`conn ${connected ? "" : "off"}`} role="status">
        <span aria-hidden>{connected ? "●" : "○"}</span> {connected ? "Live" : "Reconnecting"}
        {run && <>. Stories last scored {ago(run.at, Math.max(now, Date.parse(run.at)))}.</>}
      </p>
      {stale.length > 0 && <p className="notice">No new data from {stale.map((s) => s.source).join(" and ")} for a while. Scores may be out of date.</p>}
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
