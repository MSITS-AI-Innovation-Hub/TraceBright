// Times and counts as staff read them.

/** Seconds as a clock: 0:07, 1:23, 12:05. */
export function clock(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

/** "about 1½ min": rounded to the half minute. */
export function aboutMinutes(seconds: number): string {
  const halves = Math.round(seconds / 30);
  if (halves < 2) return "under a minute";
  const whole = Math.floor(halves / 2);
  return halves % 2 ? `${whole}½ min` : `${whole} min`;
}

/** "1 min 28 s", "45 s", "6 min". */
export function duration(seconds: number): string {
  const s = Math.max(0, Math.round(seconds));
  const m = Math.floor(s / 60);
  const r = s % 60;
  if (m === 0) return `${r} s`;
  return r ? `${m} min ${r} s` : `${m} min`;
}

export function count(n: number, one: string, many = `${one}s`): string {
  return `${n.toLocaleString("en-US")} ${n === 1 ? one : many}`;
}
