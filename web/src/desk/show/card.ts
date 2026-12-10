// The card in the middle: what it shows at each moment. Every hand-in of quotes and every group of sections that
// passes its check cuts in as it happens and holds a moment; between them, one quote found earlier at a time,
// labelled so. A function of what has been seen and the time, so a replay can be moved back and forth.
import type { Draft } from "../../api/types";
import type { Journal, Seen } from "./model";

export type CardItem =
  | { kind: "request"; id: string; show: number }
  | { kind: "plan"; id: string; show: number }
  | { kind: "hand"; id: string; show: number; who: string; n: number; f: Seen }
  | { kind: "land"; id: string; show: number; sections: number[] }
  | { kind: "reel"; id: string; show: number; f: Seen };

const HOLD = { hand: 1.7, land: 2.6, request: 0, plan: 0, reel: 0 };
const REST = { hand: 3.0, land: 3.6 };
/** Seconds between quotes found earlier; longer under reduced motion, so the card changes less often. */
export const EVERY = 5.2;
export const EVERY_STILL = 9;
/** Findings from one researcher this close together are one hand-in. */
const TOGETHER = 0.4;
/** A hand-in shown later than this after it arrived is passed over for the next. */
const STALE = 1.6;

type Raw = { kind: "plan"; seen: number } | { kind: "hand"; seen: number; t: number; who: string; n: number; f: Seen } | { kind: "land"; seen: number; sections: number[] };

/** The events that take the card, in the order the page learned of them, each with the moment it shows. */
export function programme(j: Journal): CardItem[] {
  const raw: Raw[] = [];
  if (j.planned !== null && j.planned >= 0) raw.push({ kind: "plan", seen: j.planned });
  let group: Extract<Raw, { kind: "hand" }> | null = null;
  let last = -9;
  for (const e of j.events) {
    if (e.a.kind !== "finding") continue;
    if (group && group.who === e.a.who && e.t - last < TOGETHER) {
      group.n += 1;
      if (!group.f.a.quote && e.a.quote) group.f = e;
      last = e.t;
      continue;
    }
    group = { kind: "hand", seen: e.seen, t: e.t, who: e.a.who, n: 1, f: e };
    last = e.t;
    raw.push(group);
  }
  // Sections land in groups; 3 and 12 come with the finished draft, which has its own card.
  const landed = [...j.sections].filter(([n, s]) => s >= 0 && n !== 3 && n !== 12).sort((a, b) => a[1] - b[1]);
  let land: Extract<Raw, { kind: "land" }> | null = null;
  for (const [n, s] of landed) {
    if (land && s - land.seen < 0.3) land.sections.push(n);
    else raw.push((land = { kind: "land", seen: s, sections: [n] }));
  }
  const order = { plan: 0, land: 1, hand: 2 };
  raw.sort((a, b) => a.seen - b.seen || order[a.kind] - order[b.kind]);
  const out: CardItem[] = [{ kind: "request", id: "request", show: 0 }];
  let at = 0;
  let kind: CardItem["kind"] = "request";
  for (const r of raw) {
    if (r.kind === "hand" && !r.f.a.quote) continue;
    const show = Math.max(r.seen, at + HOLD[kind]);
    if (r.kind === "hand" && show - r.seen > STALE) continue;
    if (r.kind === "plan") out.push({ kind: "plan", id: `plan`, show });
    else if (r.kind === "land") out.push({ kind: "land", id: `land-${r.sections.join("-")}`, show, sections: r.sections });
    else out.push({ kind: "hand", id: `hand-${r.f.key}`, show, who: r.who, n: r.n, f: r.f });
    at = show;
    kind = r.kind;
  }
  return out;
}

/** Where a quote is cited in the draft so far: the section, the part and which of its citations. */
export interface Cited {
  section: number;
  blockId: string;
  index: number;
}

export function citedIn(draft: Draft | null, ready: number[]): (f: Seen) => Cited | null {
  const map = new Map<string, Cited>();
  for (const s of draft?.sections ?? []) {
    if (!ready.includes(s.number)) continue;
    for (const b of s.blocks) {
      b.citations.forEach((c, index) => {
        const key = `${c.section_ref}|${c.quote.slice(0, 60)}`;
        if (!map.has(key)) map.set(key, { section: s.number, blockId: b.block_id, index });
      });
    }
  }
  return (f) => {
    if (!f.a.section_ref || !f.a.quote) return null;
    return map.get(`${f.a.section_ref}|${f.a.quote.slice(0, 60)}`) ?? null;
  };
}

/** The item on the card at `T`: the latest event, or a quote found earlier when the card has rested. */
export function cardAt(items: CardItem[], j: Journal, T: number, still: boolean, cited: (f: Seen) => Cited | null): CardItem {
  let current = items[0];
  for (const it of items) {
    if (it.show > T) break;
    current = it;
  }
  if (current.kind !== "hand" && current.kind !== "land") return current;
  const since = T - current.show - REST[current.kind];
  if (since < 0) return current;
  const every = still ? EVERY_STILL : EVERY;
  const k = Math.floor(since / every);
  const show = current.show + REST[current.kind] + k * every;
  const quoted = j.events.filter((e) => e.a.kind === "finding" && e.a.quote && e.seen <= show);
  if (!quoted.length) return current;
  // Prefer quotes already cited in a written section, so the line can run on to it.
  const citedNow = quoted.filter((e) => cited(e) !== null);
  const pool = citedNow.length ? citedNow : quoted;
  const seed = Math.floor(current.show * 10);
  let f = pool[(k * 7 + 3 + seed) % pool.length];
  if (current.kind === "hand" && f.key === current.f.key && pool.length > 1) f = pool[(k * 7 + 4 + seed) % pool.length];
  return { kind: "reel", id: `reel-${current.id}-${k}`, show, f };
}
