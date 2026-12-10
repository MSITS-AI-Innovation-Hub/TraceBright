// The run, drawn: what the map shows, worked out from the status alone, and where each mark sits. Pure, so it
// can be tested. Nothing is drawn that the status does not say: runs without the newer fields (stages,
// writers) are drawn with less, never with guesses.
import type { Draft, RunStatus, StageName } from "../../api/types";
import { counts } from "./counts";

export type MarkState = "waiting" | "working" | "checking" | "done" | "failed";
export const STAGES: StageName[] = ["search", "plan", "read", "write", "check"];
export const STAGE_WORDS: Record<StageName | "draft", string> = {
  search: "Search",
  plan: "Plan",
  read: "Read",
  write: "Write",
  check: "Check",
  draft: "Draft",
};

export interface Part {
  angle: string;
  state: MarkState;
  read: number;
  found: number;
  /** What it did last, in one sentence. */
  now: string | null;
}

export interface Topic {
  name: string;
  parts: Part[];
}

export interface MapWriter {
  name: string;
  sections: number[];
  state: MarkState;
  citations: number;
}

export interface RunModel {
  stages: Record<StageName, { state: "waiting" | "working" | "done"; detail: string | null }>;
  /** Search marks to draw. */
  searches: number;
  lead: MarkState;
  topics: Topic[];
  /** Null when the run does not say who writes what: one mark is drawn for writing. */
  writers: MapWriter[] | null;
  writeState: MarkState;
  check: MarkState;
  ready: number[];
  checked: number;
  /** The latest finding of each researcher, by angle: when it changes, that researcher flashes. */
  findings: Record<string, string>;
}

const ORDER = ["queued", "planning", "researching", "writing", "checking", "ready", "finalized"];
const topicOf = (angle: string) => angle.replace(/\s*\(\d+ of \d+\)\s*$/, "");
const leading = (detail: string | null | undefined) => {
  const m = detail?.match(/^(\d+)/);
  return m ? Number(m[1]) : null;
};

export function deriveModel(status: RunStatus, draft: Draft | null): RunModel {
  const activity = status.activity ?? [];
  const at = ORDER.indexOf(status.state);
  const failed = status.state === "failed";
  const ready = status.sections_ready ?? (draft?.sections.map((s) => s.number) ?? []);
  const { checked } = counts(status, draft);
  const leadPlanned = activity.some((a) => a.kind === "plan" && a.who === "Lead");
  const searched = activity.filter((a) => a.kind === "search" && a.who === "TraceBright");
  // Whether the activity we hold reaches back to the start of the run (it keeps the latest 60 only).
  const fromStart = activity.length > 0 && (activity.length < 60 || (activity[0].kind === "plan" && activity[0].who === "TraceBright"));

  let stages: RunModel["stages"];
  if (status.stages?.length) {
    stages = Object.fromEntries(STAGES.map((n) => [n, { state: "waiting", detail: null }])) as RunModel["stages"];
    for (const s of status.stages) stages[s.name] = { state: s.state, detail: s.detail };
  } else {
    const past = (stateIndex: number) => (at > stateIndex ? "done" : at === stateIndex ? "working" : "waiting");
    const planning = status.state === "planning";
    const researchersDone = status.researchers.length > 0 && status.researchers.every((r) => r.state === "done" || r.state === "failed");
    stages = {
      search: { state: planning ? (leadPlanned ? "done" : "working") : at > 1 || failed ? (failed && at <= 1 ? "working" : "done") : "waiting", detail: null },
      plan: { state: planning ? (leadPlanned ? "done" : activity.length ? "waiting" : "working") : at > 1 || (failed && status.researchers.length) ? "done" : "waiting", detail: null },
      read: { state: failed ? (researchersDone ? "done" : status.researchers.length ? "working" : "waiting") : past(2), detail: null },
      write: { state: failed ? "waiting" : past(3), detail: null },
      check: { state: status.state === "checking" || (status.state === "writing" && ready.length > 0) ? "working" : at >= 5 ? "done" : "waiting", detail: null },
    };
    if (failed) {
      for (const n of STAGES) if (stages[n].state === "working" && n !== "read") stages[n].state = "waiting";
    }
  }
  if (!stages.read.detail && status.researchers.length) stages.read.detail = `${status.researchers.length} researcher${status.researchers.length === 1 ? "" : "s"}`;
  if (!stages.check.detail && checked > 0) stages.check.detail = `${checked} ${checked === 1 ? "quote" : "quotes"} checked`;
  if (!stages.search.detail && fromStart && searched.length) stages.search.detail = `${searched.length} search${searched.length === 1 ? "" : "es"}`;

  const searches = leading(stages.search.detail) ?? (fromStart ? searched.length : 0) ?? 0;
  const lastBy = new Map<string, string>();
  const findings: Record<string, string> = {};
  for (const a of activity) {
    if (a.kind === "read" || a.kind === "search") lastBy.set(a.who, a.text);
    if (a.kind === "finding") {
      lastBy.set(a.who, `Found a quote in ${a.citation ?? "a source"}`);
      findings[a.who] = a.time;
    }
  }
  const topics: Topic[] = [];
  for (const r of status.researchers) {
    const name = topicOf(r.angle);
    let topic = topics.find((t) => t.name === name);
    if (!topic) topics.push((topic = { name, parts: [] }));
    topic.parts.push({ angle: r.angle, state: r.state, read: r.sections_read, found: r.findings, now: r.note ?? lastBy.get(r.angle) ?? null });
  }
  const writers: MapWriter[] | null = status.writers?.length
    ? status.writers.map((w) => ({ name: w.name, sections: w.sections, state: w.state, citations: w.citations }))
    : null;
  return {
    stages,
    searches: stages.search.state === "waiting" ? 0 : Math.max(1, searches),
    lead: stages.plan.state,
    topics,
    writers,
    writeState: stages.write.state,
    check: stages.check.state,
    ready,
    checked,
    findings,
  };
}

/** The stage being worked on, in words, for the heading and for screen readers. */
export function currentStage(model: RunModel): StageName | null {
  return [...STAGES].reverse().find((n) => model.stages[n].state === "working") ?? null;
}

// ---- Where everything sits ---------------------------------------------------------------------------
// Positions are worked out along the stage axis (u: search, plan, read, write, check, draft in turn) and the
// cross axis (v), then turned into x and y: "down" (a vertical flow, labels at the left) or "across" (a band,
// labels on top). Curves bend along the stage axis.

export type Orientation = "down" | "across";
export interface Pt {
  x: number;
  y: number;
}

export interface Layout {
  width: number;
  height: number;
  labels: { stage: StageName | "draft"; x: number; y: number }[];
  searches: Pt[];
  lead: Pt;
  parts: (Pt & { topic: number; part: number })[];
  topicBoxes: { x: number; y: number; w: number; h: number }[];
  merge: Pt;
  writers: Pt[];
  check: Pt;
  cells: (Pt & { n: number })[];
  r: number;
  cellW: number;
  cellH: number;
  orientation: Orientation;
}

const LABEL_W = 78;
const HEADER_H = 34;

/** n marks along a span: their cross positions and which line each falls on. */
function lineup(n: number, span: number, minPitch: number, maxPitch: number, gaps: number[] = []) {
  if (n === 0) return { lines: 1, at: [] as { v: number; line: number }[], pitch: maxPitch };
  const units = (count: number) => count + gaps.filter((g) => g < count).length * 0.8;
  let lines = 1;
  while (lines < 4 && span / units(Math.ceil(n / lines)) < minPitch) lines++;
  const per = Math.ceil(n / lines);
  const pitch = Math.min(maxPitch, span / Math.max(units(per), 1));
  const at: { v: number; line: number }[] = [];
  for (let line = 0; line < lines; line++) {
    const from = line * per;
    const to = Math.min(n, from + per);
    let used = 0;
    const offsets: number[] = [];
    for (let i = from; i < to; i++) {
      if (i > from && gaps.includes(i)) used += 0.8 * pitch;
      offsets.push(used);
      used += pitch;
    }
    const width = used - pitch;
    for (const o of offsets) at.push({ v: (span - width) / 2 + o, line });
  }
  return { lines, at, pitch };
}

export function layout(model: RunModel, width: number, orientation: Orientation = "down"): Layout {
  const down = orientation === "down";
  const crossStart = down ? LABEL_W + 10 : 12;
  const crossSpan = down ? Math.max(120, width - crossStart - 8) : 0;
  const lineGap = down ? 16 : 22;
  // Researchers, topics apart by a small gap.
  const partCount = model.topics.reduce((n, t) => n + t.parts.length, 0);
  const gaps: number[] = [];
  let seen = 0;
  for (const t of model.topics.slice(0, -1)) {
    seen += t.parts.length;
    gaps.push(seen);
  }
  const span = down ? crossSpan : 112;
  const reads = lineup(partCount, span, 10, 15, gaps);
  const writerCount = model.writers?.length ?? 1;
  const writes = lineup(writerCount, span, 18, down ? 40 : 18);
  const searches = lineup(model.searches, Math.min(span, down ? span : 96), 5, 7);
  const cells = lineup(12, span, down ? 17 : 19, 26);

  // Along the stage axis.
  const extents = {
    search: (searches.lines - 1) * 10,
    plan: 0,
    read: (reads.lines - 1) * lineGap,
    write: (writes.lines - 1) * lineGap,
    check: 0,
    draft: (cells.lines - 1) * (down ? 19 : 20),
  };
  const names = ["search", "plan", "read", "write", "check", "draft"] as const;
  const centre: Record<(typeof names)[number], number> = { search: 0, plan: 0, read: 0, write: 0, check: 0, draft: 0 };
  if (down) {
    let u = 16;
    const gap = 38;
    for (const n of names) {
      centre[n] = u + extents[n] / 2;
      u += extents[n] + (n === "read" ? gap + 10 : gap);
    }
  } else {
    const total = names.reduce((s, n) => s + extents[n], 0);
    const free = width - 60 - total;
    let u = 30;
    for (const n of names) {
      centre[n] = u + extents[n] / 2;
      u += extents[n] + free / 5;
    }
  }
  const toXY = (u: number, v: number): Pt => (down ? { x: crossStart + v, y: u } : { x: u, y: HEADER_H + 8 + v });
  const mid = span / 2;
  const lineU = (stage: (typeof names)[number], line: number, lines: number, step: number) => centre[stage] - ((lines - 1) * step) / 2 + line * step;

  const parts: Layout["parts"] = [];
  let index = 0;
  model.topics.forEach((t, ti) =>
    t.parts.forEach((_, pi) => {
      const p = reads.at[index++];
      parts.push({ ...toXY(lineU("read", p.line, reads.lines, lineGap), p.v), topic: ti, part: pi });
    }),
  );
  const r = Math.max(3.5, Math.min(5, reads.pitch / 2 - 1.5));
  const topicBoxes = model.topics.map((_, ti) => {
    const mine = parts.filter((p) => p.topic === ti);
    const xs = mine.map((p) => p.x);
    const ys = mine.map((p) => p.y);
    const pad = r + 4;
    return { x: Math.min(...xs) - pad, y: Math.min(...ys) - pad, w: Math.max(...xs) - Math.min(...xs) + 2 * pad, h: Math.max(...ys) - Math.min(...ys) + 2 * pad };
  });
  const readEnd = lineU("read", reads.lines - 1, reads.lines, lineGap);
  const mergeU = (readEnd + lineU("write", 0, writes.lines, lineGap)) / 2;
  const cellW = Math.max(12, Math.min(22, cells.pitch - 4));
  const cellH = down ? 15 : 16;

  const height = down ? centre.draft + extents.draft / 2 + cellH / 2 + 10 : HEADER_H + 8 + span + 12;
  return {
    width,
    height,
    orientation,
    labels: names.map((n) => (down ? { stage: n, x: 0, y: centre[n] } : { stage: n, x: centre[n], y: 12 })),
    searches: searches.at.map((p) => toXY(lineU("search", p.line, searches.lines, 10), down ? p.v : p.v + (span - Math.min(span, 96)) / 2)),
    lead: toXY(centre.plan, mid),
    parts,
    topicBoxes,
    merge: toXY(mergeU, mid),
    writers: writes.at.map((p) => toXY(lineU("write", p.line, writes.lines, lineGap), p.v)),
    check: toXY(centre.check, mid),
    cells: cells.at.map((p, i) => ({ ...toXY(lineU("draft", p.line, cells.lines, down ? 19 : 20), p.v), n: i + 1 })),
    r,
    cellW,
    cellH,
  };
}

/** A curve from a to b that leaves and arrives along the stage axis. */
export function curve(a: Pt, b: Pt, orientation: Orientation): string {
  if (orientation === "down") {
    const m = (a.y + b.y) / 2;
    return `M${a.x.toFixed(1)},${a.y.toFixed(1)} C${a.x.toFixed(1)},${m.toFixed(1)} ${b.x.toFixed(1)},${m.toFixed(1)} ${b.x.toFixed(1)},${b.y.toFixed(1)}`;
  }
  const m = (a.x + b.x) / 2;
  return `M${a.x.toFixed(1)},${a.y.toFixed(1)} C${m.toFixed(1)},${a.y.toFixed(1)} ${m.toFixed(1)},${b.y.toFixed(1)} ${b.x.toFixed(1)},${b.y.toFixed(1)}`;
}

/** A point moved along the stage axis, to start or end a curve at a mark's edge. */
export function nudge(p: Pt, by: number, orientation: Orientation): Pt {
  return orientation === "down" ? { x: p.x, y: p.y + by } : { x: p.x + by, y: p.y };
}
