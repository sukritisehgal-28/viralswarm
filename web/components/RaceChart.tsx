"use client";
import { useEffect, useMemo, useRef, useState } from "react";
import type { Replay } from "@/lib/types";
import { day, HOUR, when } from "@/lib/time";

const H = 300, TOP = 34, BOTTOM = 26, LEFT = 34, RIGHT = 12, ALARM_SCORE = 45;

type Props = {
  data: Replay; hour: number; cases: Set<number>; deal: number; alarm: number | null; onPick: (hour: number) => void;
};

/** One line per story. The case is coloured; everything else that month is grey context. */
export function RaceChart({ data, hour, cases, deal, alarm, onPick }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const [W, setW] = useState(900);
  const [hover, setHover] = useState<number | null>(null);
  useEffect(() => {
    if (!box.current) return;
    const o = new ResizeObserver(([e]) => { if (e) setW(Math.max(320, e.contentRect.width)); });
    o.observe(box.current);
    return () => o.disconnect();
  }, []);
  const last = data.frames.length - 1;
  const x = (h: number) => LEFT + (h / last) * (W - LEFT - RIGHT);
  const y = (s: number) => TOP + (1 - s / 100) * (H - TOP - BOTTOM);
  const start = Date.parse(data.start);

  const { others, mine } = useMemo(() => {
    const paths = new Map<number, string>(), seenAt = new Map<number, number>();
    const own: (number | null)[] = [];
    data.frames.forEach((frame, h) => {
      let best: number | null = null;
      for (const [id, score] of frame) {
        if (cases.has(id)) { best = Math.max(best ?? 0, score); continue; }
        const joined = seenAt.get(id) === h - 1;
        paths.set(id, `${paths.get(id) ?? ""}${joined ? "L" : "M"}${x(h).toFixed(1)} ${y(score).toFixed(1)}`);
        seenAt.set(id, h);
      }
      own.push(best);
    });
    let d = "", drawing = false;
    own.forEach((s, h) => {
      if (s === null) { drawing = false; return; }
      d += `${drawing ? "L" : "M"}${x(h).toFixed(1)} ${y(s).toFixed(1)}`;
      drawing = true;
    });
    return { others: [...paths.values()].join(""), mine: { d, own } };
    // x and y depend only on W and the number of frames
  }, [data, cases, W]); // eslint-disable-line react-hooks/exhaustive-deps

  const at = hover ?? hour;
  const frame = [...(data.frames[at] ?? [])].sort((a, b) => b[1] - a[1]);
  const score = mine.own[at] ?? null;
  const pick = (clientX: number) => {
    const r = box.current?.getBoundingClientRect();
    if (!r) return 0;
    return Math.min(last, Math.max(0, Math.round(((clientX - r.left - LEFT) / (W - LEFT - RIGHT)) * last)));
  };
  const every = W < 560 ? 10 : 5;      // days between dates, so they never touch
  const ticks = Array.from({ length: Math.floor(last / 24 / every) + 1 }, (_, i) => i * every * 24);
  const marks = [
    ...(alarm === null ? [] : [{ h: alarm, text: "First alarm", cls: "alarm", row: 0 }]),
    ...(deal >= 0 && deal <= last ? [{ h: deal, text: "First deal", cls: "deal", row: 1 }] : []),
  ].filter((m) => m.h <= hour);
  const clip = `past-${data.name}`;
  const tipLeft = x(at) > W * 0.62;
  return (
    <div className="chart" ref={box} onPointerMove={(e) => setHover(pick(e.clientX))} onPointerLeave={() => setHover(null)}
      onClick={(e) => onPick(pick(e.clientX))}>
      <div className="legend">
        <span><i className="k case" /> {data.title}</span><span><i className="k other" /> Every other story</span>
      </div>
      <svg width={W} height={H} role="img" aria-label={`Story scores over ${Math.round(data.days)} days. The tables below list the same values.`}>
        <defs><clipPath id={clip}><rect x={0} y={0} width={x(hour) + 1} height={H} /></clipPath></defs>
        {[0, 50, 100].map((s) => <g key={s}><line x1={LEFT} x2={W - RIGHT} y1={y(s)} y2={y(s)} className="grid" />
          <text x={LEFT - 6} y={y(s) + 4} textAnchor="end">{s}</text></g>)}
        <line x1={LEFT} x2={W - RIGHT} y1={y(ALARM_SCORE)} y2={y(ALARM_SCORE)} className="limit" />
        {ticks.map((h) => <text key={h} x={x(h)} y={H - 6} textAnchor={h === 0 ? "start" : "middle"}>{day(start + h * HOUR)}</text>)}
        <g clipPath={`url(#${clip})`}>
          <path d={others} className="others" />
          <path d={mine.d} className="mine-halo" />
          <path d={mine.d} className="mine" />
        </g>
        <text x={W - RIGHT} y={y(ALARM_SCORE) - 5} textAnchor="end">Alarm needs {ALARM_SCORE}</text>
        {marks.map((m) => {
          const right = x(m.h) > W - 90;
          return (
            <g key={m.text} className={`mark ${m.cls}`}>
              <line x1={x(m.h)} x2={x(m.h)} y1={m.row * 14 + 4} y2={y(0)} />
              <text x={x(m.h) + (right ? -5 : 5)} y={m.row * 14 + 13} textAnchor={right ? "end" : "start"}>{m.text}</text>
            </g>
          );
        })}
        {hover !== null && <line x1={x(at)} x2={x(at)} y1={TOP} y2={y(0)} className="cross" />}
        {score !== null && at <= hour && <circle cx={x(at)} cy={y(score)} r={5} className="head" />}
      </svg>
      {hover !== null && (
        <div className="tip" style={tipLeft ? { right: W - x(at) + 12 } : { left: x(at) + 12 }}>
          <b>{when(start + at * HOUR)} UTC</b>
          {frame.slice(0, 4).map(([id, s, v]) => (
            <span key={id} className={cases.has(id) ? "case" : ""}><em>{s}</em> {data.titles[id]} <small>{v} outlets</small></span>
          ))}
          {frame.length === 0 && <span>Nothing stood out</span>}
        </div>
      )}
    </div>
  );
}
