export const HOUR = 3_600_000;

export const when = (t: string | number | Date) =>
  new Date(t).toLocaleString("en-US", { month: "short", day: "numeric", hour: "numeric", timeZone: "UTC" });

export const day = (t: string | number | Date) =>
  new Date(t).toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" });

export function ago(t: string, now: number): string {
  const s = Math.max(0, Math.round((now - Date.parse(t)) / 1000));
  if (s < 60) return `${s}s ago`;
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 172_800) return `${Math.floor(s / 3600)} h ago`;
  return `${Math.floor(s / 86_400)} days ago`;
}

/** Time left until a deadline, short. */
export function until(t: string, now: number): string {
  const min = Math.ceil((Date.parse(t) - now) / 60_000);
  return min <= 0 ? "due now" : min < 60 ? `${min} min left` : `${Math.round(min / 60)} h left`;
}

export const num = (n: number) => n.toLocaleString("en-US");
