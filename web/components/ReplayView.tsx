"use client";
import { useEffect, useMemo, useState } from "react";
import type { CaseSummary, Replay, ReplayIndex } from "@/lib/types";
import { day, HOUR, num, when } from "@/lib/time";
import { RaceChart } from "./RaceChart";

const SPEEDS = [6, 12, 24] as const;       // hours of history per second

function outcome(c: CaseSummary): { key: string; mark: string; text: string } {
  if (!c.first_alarm || c.days_before_deal === null) return { key: "missed", mark: "✕", text: "Missed" };
  if (c.days_before_deal <= 0) return { key: "late", mark: "▲", text: `${Math.abs(c.days_before_deal)} day too late` };
  return { key: "passed", mark: "✓", text: `${c.days_before_deal} days before the first deal` };
}

export function ReplayView() {
  const [index, setIndex] = useState<ReplayIndex | null>(null);
  const [name, setName] = useState("moodeng");
  const [data, setData] = useState<Replay | null>(null);
  const [error, setError] = useState(false);

  useEffect(() => { fetch("/api/replays").then((r) => r.json()).then(setIndex).catch(() => setError(true)); }, []);
  useEffect(() => {
    let current = true;
    setData(null);
    fetch(`/api/replays/${name}`).then((r) => r.json()).then((d) => { if (current) setData(d as Replay); }).catch(() => setError(true));
    return () => { current = false; };
  }, [name]);

  if (error) return <p className="empty">The past cases could not be loaded. Reload the page to try again.</p>;
  if (!index) return <p className="empty">Loading past cases.</p>;
  const caught = index.cases.filter((c) => c.first_alarm).length;
  const early = index.cases.filter((c) => (c.days_before_deal ?? -1) > 0).length;
  const { total } = index;
  return (
    <>
      <p className="lead">
        Six real moments, replayed hour by hour. The detector sees only news published by that hour.
        It caught {caught} of {index.cases.length}, {early} of them before the first brand deal, with {total.false_per_day} false alarms a day.
      </p>
      <div className="cases" role="group" aria-label="Choose a case">
        {index.cases.map((c) => {
          const o = outcome(c);
          return (
            <button key={c.name} aria-pressed={c.name === name} onClick={() => setName(c.name)}>
              <b>{c.title}</b>
              <span className={`verdict ${o.key}`}><span aria-hidden>{o.mark}</span> {o.text}</span>
              <small>{day(c.first_article)}, {c.first_article.slice(0, 4)}{c.use === "test" ? " · held-out test" : ""}</small>
            </button>
          );
        })}
      </div>
      {data ? <Player key={data.name} data={data} /> : <p className="empty tall">Loading the news from that month.</p>}
      <section>
        <h2>How this was measured</h2>
        <ul className="plain">
          <li>Alarm limits were chosen on three cases, then run once on the three marked held-out test.</li>
          <li>{num(total.alarms)} alarms in {total.days} days were judged one by one: {total.useful} were a newly famous person, pet or meme. The rest were mostly celebrities, politics and films.</li>
          <li>The judging was done by {total.labelled_by}.</li>
          <li>News only. Old Bluesky posts were not available, so the two-source gate is not part of these numbers.</li>
        </ul>
      </section>
    </>
  );
}

function Player({ data }: { data: Replay }) {
  const start = Date.parse(data.start), last = data.frames.length - 1;
  const hourOf = (t: string) => Math.round((Date.parse(t) - start) / HOUR);
  const [hour, setHour] = useState(last);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState<number>(12);

  useEffect(() => {
    if (!playing) return;
    const t = setInterval(() => setHour((h) => Math.min(h + 1, last)), 1000 / speed);
    return () => clearInterval(t);
  }, [playing, speed, last]);
  useEffect(() => { if (hour >= last) setPlaying(false); }, [hour, last]);

  const play = () => {
    if (!playing && hour >= last) setHour(Math.max(0, hourOf(data.first_article) - 36));
    setPlaying(!playing);
  };
  const cases = useMemo(() => new Set(data.case_ids), [data]);
  const frame = [...(data.frames[hour] ?? [])].sort((a, b) => b[1] - a[1]);
  const now = start + hour * HOUR;
  const deal = hourOf(data.deal);
  const alarms = data.alarms.filter((a) => hourOf(a.at) <= hour);
  return (
    <>
      <section className="player">
        <div className="controls">
          <button className="play" onClick={play}>{playing ? "Pause" : hour >= last ? "Play from the start" : "Play"}</button>
          <input type="range" min={0} max={last} value={hour} aria-label="Hour" aria-valuetext={when(now)}
            onChange={(e) => { setPlaying(false); setHour(Number(e.target.value)); }} />
          <output>{when(now)} UTC</output>
          <label>Speed <select value={speed} onChange={(e) => setSpeed(Number(e.target.value))}>
            {SPEEDS.map((s) => <option key={s} value={s}>{s} hours a second</option>)}
          </select></label>
        </div>
        <RaceChart data={data} hour={hour} cases={cases} deal={deal}
          alarm={data.first_alarm ? hourOf(data.first_alarm.at) : null} onPick={(h) => { setPlaying(false); setHour(h); }} />
        <p className="sub">First deal: {data.deal_note}, {day(data.deal)}.</p>
      </section>
      <div className="two">
        <section>
          <h2>Strongest stories at this hour</h2>
          <div className="scroll"><table>
            <thead><tr><th>Story</th><th className="n">Score</th><th className="n">Outlets</th></tr></thead>
            <tbody>{frame.slice(0, 8).map(([id, score, voices, alarmed]) => (
              <tr key={id} className={cases.has(id) ? "case" : ""}>
                <td className="title">{alarmed ? <span className="chip alarm"><span aria-hidden>▲</span> Alarm</span> : null} {data.titles[id]}</td>
                <td className="n strong">{score}</td><td className="n">{voices}</td>
              </tr>))}</tbody>
          </table></div>
          {frame.length === 0 && <p className="empty">Nothing stood out at this hour.</p>}
        </section>
        <section>
          <h2>Alarms so far: {alarms.length}</h2>
          <div className="scroll tallbox"><table>
            <thead><tr><th>When</th><th>Story</th><th>Judged</th></tr></thead>
            <tbody>{alarms.slice().reverse().map((a) => (
              <tr key={`${a.story}-${a.at}`} className={a.is_case ? "case" : ""}>
                <td className="nowrap">{when(a.at)}</td><td className="title">{a.title}</td>
                <td className="nowrap">{a.useful === null ? "Not judged" : a.useful ? "✓ Useful" : "False alarm"}</td>
              </tr>))}</tbody>
          </table></div>
        </section>
      </div>
    </>
  );
}
