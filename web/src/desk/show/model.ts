// The run screen, worked out: what the picture shows at a moment, from the status, the events the page has seen,
// the partial draft and the time. Pure and tested. Nothing here guesses: a number a run does not carry is null and
// is left off the screen, never shown as zero.
import type { Activity, Draft, ResearcherStatus, RunStatus, StageName, WriterStatus } from "../../api/types";
import { TEMPLATE } from "../../lib/template";

export type Phase = "queued" | "search" | "plan" | "read" | "write" | "check" | "ready" | "stopped";

export const STAGES: StageName[] = ["search", "plan", "read", "write", "check"];

/** Where the run is: the stage at work, as the status says it. Runs saved before stages fall back on the state. */
export function phaseOf(status: RunStatus): Phase {
  if (status.state === "failed") return "stopped";
  if (status.state === "ready" || status.state === "finalized") return "ready";
  const stages = status.stages ?? [];
  for (const n of ["write", "check", "read", "plan", "search"] as StageName[]) {
    if (stages.some((s) => s.name === n && s.state === "working")) return n;
  }
  switch (status.state) {
    case "planning":
      return "plan";
    case "researching":
      return "read";
    case "writing":
      return "write";
    case "checking":
      return "check";
    default:
      return "queued";
  }
}

/** Seconds from the start of the run to a time the status gives; null when it gives none. */
export function at(startedMs: number, iso: string | null | undefined): number | null {
  if (!iso) return null;
  const t = Date.parse(iso);
  return Number.isFinite(t) ? (t - startedMs) / 1000 : null;
}

export const mmss = (s: number) => {
  const v = Math.max(0, Math.floor(s));
  return `${Math.floor(v / 60)}:${String(v % 60).padStart(2, "0")}`;
};
export const secs = (s: number) => (s < 1.5 ? "1 s" : `${Math.round(s)} s`);
const series = (ns: (number | string)[]) => (ns.length < 2 ? String(ns[0]) : `${ns.slice(0, -1).join(", ")} and ${ns[ns.length - 1]}`);

// ---------------------------------------------------------------- what the page has seen

/** An event of the run as the page learned of it: `t` is when it happened, `seen` when the page knew (both in
 * seconds from the start). In a replay they are the same; live, `seen` is when the status brought it. */
export interface Seen {
  key: string;
  a: Activity;
  t: number;
  seen: number;
}

/** Everything the page has seen of the run so far. */
export interface Journal {
  /** Every event seen, in the order it happened. */
  events: Seen[];
  /** Each section written and checked, and when the page first saw it so. */
  sections: Map<number, number>;
  /** When the page first saw the researchers named (the plan). */
  planned: number | null;
}

export const activityKey = (a: Activity) => `${a.time}|${a.kind}|${a.who}|${a.section_ref ?? ""}|${a.text}`;

export function emptyJournal(): Journal {
  return { events: [], sections: new Map(), planned: null };
}

/** Adds what a status (and, in a replay, the whole history up to now) shows to what the page has seen. `T` is
 * the moment on the screen; `first` marks what was already there when the page opened, which is shown as past. */
export function record(j: Journal, status: RunStatus, history: Activity[] | null, T: number, first: boolean): Journal {
  const started = Date.parse(status.started);
  const known = new Set(j.events.map((e) => e.key));
  let added = false;
  const events = [...j.events];
  for (const a of history ?? status.activity ?? []) {
    const key = activityKey(a);
    if (known.has(key)) continue;
    known.add(key);
    const t = at(started, a.time) ?? T;
    // A replay knows each event at its own time; live, the page knows it now (or, when it opened, as past).
    events.push({ key, a, t, seen: history || first ? Math.min(t, T) : Math.max(t, T) });
    added = true;
  }
  if (added) events.sort((x, y) => x.t - y.t);
  let sections = j.sections;
  for (const n of status.sections_ready ?? []) {
    if (!sections.has(n)) {
      if (sections === j.sections) sections = new Map(sections);
      sections.set(n, first ? -1 : T);
    }
  }
  const planned = j.planned ?? (status.researchers.length ? (first ? -1 : T) : null);
  if (!added && sections === j.sections && planned === j.planned) return j;
  return { events: added ? events : j.events, sections, planned };
}

/** What the page had seen by `T`: for a replay moved back. */
export function prune(j: Journal, T: number): Journal {
  const events = j.events.filter((e) => e.seen <= T);
  const sections = new Map([...j.sections].filter(([, s]) => s <= T));
  const planned = j.planned !== null && j.planned <= T ? j.planned : null;
  if (events.length === j.events.length && sections.size === j.sections.size && planned === j.planned) return j;
  return { events, sections, planned };
}

// ---------------------------------------------------------------- the left column: searches and researchers

/** "12 searches · 55 sections": the one line that stands under the library before the researchers come. */
export function searchLine(status: RunStatus, j: Journal): string | null {
  const stage = status.stages?.find((s) => s.name === "search");
  const ran = (stage && stage.state !== "waiting") || j.events.some((e) => e.a.kind === "search" && e.a.who === "TraceBright");
  if (!ran) return null;
  const count = j.events.filter((e) => e.a.kind === "search" && e.a.who === "TraceBright").length;
  const searches = stage?.detail ?? (count ? `${count} ${count === 1 ? "search" : "searches"}` : null);
  const hits = status.search_hits?.length;
  const reached = typeof hits === "number" && hits > 0 ? `${hits.toLocaleString("en-US")} sections` : null;
  return [searches, reached].filter(Boolean).join(" · ") || null;
}

export type RowState = "waiting" | "reading" | "handed" | "done" | "failed";

export interface Tile {
  ref: string;
  lit: boolean;
}

export interface Row {
  key: string;
  name: string;
  /** Researchers in the row: more than one when the parts of a topic share a row. */
  parts: number;
  state: RowState;
  read: number;
  found: number;
  /** Quotes code refused; null when the run does not say. */
  refused: number | null;
  /** Researchers in the row that stopped. */
  stopped: number;
  /** Seconds since it started, while it works; how long it took, once done. Null when unknown. */
  since: number | null;
  took: number | null;
  tiles: Tile[];
}

export const topicOf = (angle: string) => angle.replace(/\s*\((\d+ of \d+|\d+)\)$/, "");

function tilesOf(r: ResearcherStatus, j: Journal): Tile[] {
  if (r.read_refs) {
    const lit = new Set(r.found_refs ?? []);
    return r.read_refs.map((ref) => ({ ref, lit: lit.has(ref) }));
  }
  // Older runs: what the events say this researcher read, and where its quotes were found.
  const found = new Set(j.events.filter((e) => e.a.kind === "finding" && e.a.who === r.angle && e.a.section_ref).map((e) => e.a.section_ref!));
  const seen = new Set<string>();
  const out: Tile[] = [];
  for (const e of j.events) {
    if (e.a.kind !== "read" || e.a.who !== r.angle || !e.a.section_ref || seen.has(e.a.section_ref)) continue;
    seen.add(e.a.section_ref);
    out.push({ ref: e.a.section_ref, lit: found.has(e.a.section_ref) });
  }
  return out;
}

function rowOf(r: ResearcherStatus, j: Journal, T: number, started: number): Row {
  const handed = j.events.filter((e) => e.a.kind === "finding" && e.a.who === r.angle).length;
  const found = Math.max(r.findings, handed);
  const a = at(started, r.started);
  const b = at(started, r.ended);
  const state: RowState =
    r.state === "failed" ? "failed" : r.state === "done" ? "done" : r.state === "working" ? (found ? "handed" : "reading") : "waiting";
  return {
    key: r.angle,
    name: r.angle,
    parts: 1,
    state,
    read: r.sections_read,
    found,
    refused: typeof r.refused === "number" ? r.refused : null,
    stopped: r.state === "failed" ? 1 : 0,
    since: a !== null && (state === "reading" || state === "handed") ? Math.max(0, T - a) : null,
    took: a !== null && b !== null ? Math.max(0, b - a) : null,
    tiles: tilesOf(r, j),
  };
}

/** One row a researcher, or, when they do not fit, one row a topic with its parts together. */
export function researcherRows(status: RunStatus, j: Journal, T: number, byTopic: boolean): Row[] {
  const started = Date.parse(status.started);
  const rows = status.researchers.map((r) => rowOf(r, j, T, started));
  if (!byTopic) return rows;
  const topics = new Map<string, Row[]>();
  status.researchers.forEach((r, i) => {
    const name = topicOf(r.angle);
    topics.set(name, [...(topics.get(name) ?? []), rows[i]]);
  });
  return [...topics].map(([name, parts]) => {
    const working = parts.filter((p) => p.state === "reading" || p.state === "handed");
    const found = parts.reduce((n, p) => n + p.found, 0);
    const state: RowState = working.length
      ? found
        ? "handed"
        : "reading"
      : parts.every((p) => p.state === "waiting")
        ? "waiting"
        : parts.every((p) => p.state === "failed")
          ? "failed"
          : "done";
    const sinces = working.map((p) => p.since).filter((s): s is number => s !== null);
    const all = status.researchers.filter((r) => topicOf(r.angle) === name);
    const starts = all.map((r) => at(started, r.started)).filter((s): s is number => s !== null);
    const ends = all.map((r) => at(started, r.ended));
    const refused = parts.every((p) => p.refused !== null) ? parts.reduce((n, p) => n + (p.refused ?? 0), 0) : null;
    return {
      key: name,
      name,
      parts: parts.length,
      state,
      read: parts.reduce((n, p) => n + p.read, 0),
      found,
      refused,
      stopped: parts.reduce((n, p) => n + p.stopped, 0),
      since: sinces.length ? Math.max(...sinces) : null,
      took: state === "done" && starts.length && ends.every((e) => e !== null) ? Math.max(...(ends as number[])) - Math.min(...starts) : null,
      tiles: parts.flatMap((p) => p.tiles),
    };
  });
}

export type RowForm = "full" | "topics" | "compact";

/** How the researchers are drawn in the space kept for them: a row of two lines each, or by topic, or by topic on
 * one line each. `full` and `compact` are how many two-line and one-line rows fit. */
export function rowForm(status: RunStatus, full: number, compact: number): { form: RowForm; byTopic: boolean; shown: number } {
  const n = status.researchers.length;
  const topics = new Set(status.researchers.map((r) => topicOf(r.angle))).size;
  if (n <= full) return { form: "full", byTopic: false, shown: n };
  if (topics <= full) return { form: "topics", byTopic: true, shown: topics };
  if (n <= compact) return { form: "compact", byTopic: false, shown: n };
  return { form: "compact", byTopic: true, shown: Math.min(topics, compact) };
}

export interface Researchers {
  title: string;
  sub: string;
  read: string | null;
}

export function researchersHead(status: RunStatus): Researchers {
  const rs = status.researchers;
  const working = rs.filter((r) => r.state === "working").length;
  const finished = rs.length > 0 && rs.every((r) => r.state === "done" || r.state === "failed");
  const lost = rs.filter((r) => r.state === "failed").length;
  const sub = working > 1 ? `${working} at work at once` : working === 1 ? "1 still at work" : finished ? (lost ? `${lost} stopped` : "all done") : "";
  // Sections read: each section once, as the sources count them; older runs, as the researchers do.
  const fromSources = status.sources?.length ? status.sources.reduce((n, s) => n + s.read.length, 0) : null;
  const total = fromSources ?? rs.reduce((n, r) => n + r.sections_read, 0);
  return { title: `${rs.length} ${rs.length === 1 ? "researcher" : "researchers"}`, sub, read: total ? `${total.toLocaleString("en-US")} sections read` : null };
}

// ---------------------------------------------------------------- the middle: the two counts

export interface Tallies {
  quotes: number;
  /** Quotes code refused; null when the run does not say. */
  refused: number | null;
  citations: number;
  checked: number;
}

export function tallies(status: RunStatus, draft: Draft | null, j: Journal): Tallies {
  const events = j.events.filter((e) => e.a.kind === "finding").length;
  const sum = status.researchers.reduce((n, r) => n + r.findings, 0);
  const quotes = typeof status.quotes_found === "number" ? status.quotes_found : Math.max(sum, events);
  const all = status.researchers.length > 0 && status.researchers.every((r) => typeof r.refused === "number");
  const refused = typeof status.quotes_refused === "number" ? status.quotes_refused : all ? status.researchers.reduce((n, r) => n + (r.refused ?? 0), 0) : null;
  let checked = status.citations_checked;
  let citations = status.citations_verified;
  if (!checked && draft) {
    // The status has not counted the sections already delivered: count their own checks.
    const cites = draft.sections.flatMap((s) => s.blocks).flatMap((b) => b.citations);
    checked = cites.length;
    citations = cites.filter((c) => c.check === "verified").length;
  }
  return { quotes, refused, citations, checked };
}

// ---------------------------------------------------------------- the right: the draft's 12 sections

export type Mark = "ok" | "bad";

export interface BlockMarks {
  id: string;
  marks: Mark[];
}

export type SectionState = "idle" | "writing" | "checking" | "back" | "ready" | "last3" | "last12" | "unwritten";

export interface SectionView {
  n: number;
  title: string;
  state: SectionState;
  /** The writer's time so far, while it works. */
  since: number | null;
  blocks: BlockMarks[];
  cites: number;
  bad: number;
  /** Section 12: the items for staff. */
  items: number | null;
}

const writerOf = (writers: WriterStatus[], n: number) => writers.find((w) => w.sections.includes(n));

export function sectionViews(status: RunStatus, draft: Draft | null, phase: Phase, T: number): SectionView[] {
  const started = Date.parse(status.started);
  const ready = new Set(status.sections_ready ?? draft?.sections.map((s) => s.number) ?? []);
  const writers = status.writers ?? [];
  return TEMPLATE.map((title, i) => {
    const n = i + 1;
    const base: SectionView = { n, title, state: "idle", since: null, blocks: [], cites: 0, bad: 0, items: null };
    const section = draft?.sections.find((s) => s.number === n);
    if (ready.has(n) || (phase === "ready" && section)) {
      const blocks = (section?.blocks ?? []).map((b) => ({ id: b.block_id, marks: b.citations.map((c): Mark => (c.check === "verified" ? "ok" : "bad")) }));
      const marks = blocks.flatMap((b) => b.marks);
      const items = n === 12 && draft ? draft.flags.filter((f) => !f.resolved).length : null;
      return { ...base, state: "ready", blocks, cites: marks.length, bad: marks.filter((m) => m === "bad").length, items };
    }
    if (phase === "stopped") return { ...base, state: "unwritten" };
    const w = writerOf(writers, n);
    const since = w ? at(started, w.started) : null;
    const timer = since !== null ? Math.max(0, T - since) : null;
    if (n === 3) return { ...base, state: phase === "write" || phase === "check" ? "last3" : "idle" };
    if (!w || w.state === "waiting") return base;
    if (w.state === "working") {
      // Sent back: what code says it returned; on older runs, a writer at work again after its first check.
      const back = typeof w.returned === "number" ? w.returned > 0 : w.citations > 0;
      return { ...base, state: back ? "back" : "writing", since: timer };
    }
    if (w.state === "checking") return { ...base, state: "checking", since: timer };
    if (w.state === "done" && n === 12) return { ...base, state: "last12" };
    return base;
  });
}

export function draftLine(phase: Phase, sections: SectionView[]): string {
  const written = sections.filter((s) => s.state === "ready").length;
  if (phase === "stopped") return "not finished";
  return written ? `${written} of 12 written` : "12 sections";
}

// ---------------------------------------------------------------- the bottom: the line about now, and the strip

export interface Caption {
  a: string;
  b: string;
}

export function caption(phase: Phase, status: RunStatus, t: Tallies): Caption {
  const rs = status.researchers;
  const writers = status.writers ?? [];
  switch (phase) {
    case "queued":
      return { a: "Request received", b: "" };
    case "search":
      return { a: "Searching the library", b: "every kind of source, at the same time" };
    case "plan":
      return { a: "Planning the research", b: "one model reads what the searches found" };
    case "read": {
      const working = rs.filter((r) => r.state === "working").length;
      if (!t.quotes) return { a: `${working || rs.length || ""} researchers reading at once`.trim(), b: "each hands in quotes; code checks every one" };
      return { a: "Code is checking the quotes", b: working ? `${working} ${working === 1 ? "researcher" : "researchers"} still at work` : "every researcher has handed in" };
    }
    case "write": {
      const busy = writers.filter((w) => w.state === "working" || w.state === "checking").length;
      const waiting = writers.filter((w) => w.state === "waiting").length;
      if (!writers.length || waiting) return { a: `${writers.length || ""} writers starting`.replace(/^ /, ""), b: "the longest section goes first" };
      return { a: busy === 1 ? "1 writer still writing" : `${busy} writers at once`, b: "code checks each section; some are sent back" };
    }
    case "check": {
      const r = status.review;
      if (!r) return { a: "One more read of the whole draft", b: "an editor, a claim check, then every quote" };
      const claims = typeof r.parts === "number" ? (r.parts_checked < r.parts ? `claim check: ${r.parts_checked} of ${r.parts} parts` : "claim check done") : null;
      const editor = r.editor === "reading" ? "editor reading" : r.editor === "done" ? "editor done" : null;
      return { a: "One more read of the whole draft", b: [claims, editor].filter(Boolean).join(" · ") || "code checks every quote" };
    }
    case "ready":
      return { a: "Ready", b: t.checked ? `${t.citations} of ${t.checked} quotes found word for word` : "" };
    default:
      return { a: "Stopped", b: "nothing more is running" };
  }
}

export interface StripStage {
  name: StageName;
  label: string;
  a: number;
  b: number;
  on: boolean;
}

export interface Strip {
  /** Seconds the strip spans. */
  domain: number;
  /** The moment shown: now, or when the run ended. */
  end: number;
  stages: StripStage[];
  researchers: [number, number][];
  writers: [number, number][];
  usual: number | null;
  finish: { kind: "ready" | "stopped"; at: number } | null;
}

const NAMES: Record<StageName, string> = { search: "Search", plan: "Plan", read: "Read", write: "Write", check: "Check" };

/** The moment a run ended, from what it says: the usage's seconds, else the last stage's end, else its last update. */
export function endOf(status: RunStatus): number | null {
  const started = Date.parse(status.started);
  if (status.state === "ready" || status.state === "finalized") {
    if (typeof status.usage?.seconds === "number") return status.usage.seconds;
    const ends = (status.stages ?? []).map((s) => at(started, s.ended)).filter((s): s is number => s !== null);
    if (ends.length) return Math.max(...ends);
    return at(started, status.updated);
  }
  if (status.state === "failed") return at(started, status.updated);
  return null;
}

export function strip(status: RunStatus, phase: Phase, T: number): Strip {
  const started = Date.parse(status.started);
  const ended = endOf(status);
  const end = ended ?? T;
  const typical = status.typical_seconds ?? null;
  const domain = Math.max((typical ?? 90) * 1.3, end * 1.06, 10);
  const stages: StripStage[] = [];
  for (const s of status.stages ?? []) {
    const a = at(started, s.started);
    if (a === null) continue;
    const b = at(started, s.ended);
    const on = s.state === "working" && phase !== "stopped" && phase !== "ready";
    stages.push({ name: s.name, label: `${NAMES[s.name]} ${b !== null ? secs(b - a) : mmss(end - a)}`, a, b: b ?? end, on });
  }
  const span = (x: { started?: string | null; ended?: string | null }): [number, number] | null => {
    const a = at(started, x.started);
    if (a === null) return null;
    return [a, at(started, x.ended) ?? end];
  };
  return {
    domain,
    end,
    stages,
    researchers: status.researchers.map(span).filter((s): s is [number, number] => s !== null),
    writers: (status.writers ?? []).map(span).filter((s): s is [number, number] => s !== null),
    usual: typical,
    finish: phase === "ready" ? { kind: "ready", at: end } : phase === "stopped" ? { kind: "stopped", at: end } : null,
  };
}

/** "Sections 4 and 5": for the card when a group of sections lands. */
export const sectionsWords = (ns: number[]) => `${ns.length === 1 ? "Section" : "Sections"} ${series(ns)}`;

/** The point a finding makes, without the citation the engine puts first ("34 CFR 361.42: The unit must …"). */
export function pointOf(a: Activity): string {
  const text = a.text ?? "";
  if (a.citation && text.startsWith(`${a.citation}:`)) return text.slice(a.citation.length + 1).trim();
  const colon = text.indexOf(": ");
  return colon > 0 && colon < 60 ? text.slice(colon + 2).trim() : text;
}
