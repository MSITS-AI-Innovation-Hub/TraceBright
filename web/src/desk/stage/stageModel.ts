// The stage: which part of the run is in focus, how each column is drawn, and the words that go with it.
// Pure, worked out from the status alone; nothing here guesses.
import type { Activity, Draft, RunStatus, StageName } from "../../api/types";
import { TEMPLATE } from "../../lib/template";
import type { MarkState, Part, RunModel } from "../light/mapModel";

export type Focus = StageName | "done" | "failed" | "queued";
/** focus: large and detailed; side: working beside the focus; done: settled and quiet; waiting: a faint outline. */
export type ColumnMode = "focus" | "side" | "done" | "waiting";
export type Column = StageName | "draft";

export function focusOf(model: RunModel, status: RunStatus): Focus {
  if (status.state === "failed") return "failed";
  if (status.state === "ready" || status.state === "finalized") return "done";
  const s = model.stages;
  if (s.write.state === "working") return "write";
  if (s.check.state === "working") return "check";
  if (s.read.state === "working") return "read";
  if (s.plan.state === "working") return "plan";
  if (s.search.state === "working") return "search";
  return "queued";
}

export function columnModes(model: RunModel, focus: Focus): Record<Column, ColumnMode> {
  const modes = {} as Record<Column, ColumnMode>;
  for (const n of ["search", "plan", "read", "write", "check"] as StageName[]) {
    const state = model.stages[n].state;
    if (focus === "done") modes[n] = "done";
    else if (n === focus || (focus === "failed" && state === "working")) modes[n] = "focus";
    else if (state === "done") modes[n] = "done";
    else if (state === "working") modes[n] = "side";
    else modes[n] = "waiting";
  }
  modes.draft = focus === "write" || focus === "check" || focus === "done" || model.ready.length > 0 ? "focus" : "waiting";
  // While the first stages work, the empty draft waits faintly; once writing starts it shares the focus.
  return modes;
}

const STOPPED_WHILE: Record<StageName, string> = { search: "searching the library", plan: "planning the research", read: "reading the library", write: "writing the draft", check: "checking the quotes" };

/** What the stage is doing, in words: the heading of the stage and what screen readers hear. */
export function stageWords(focus: Focus, model: RunModel): string {
  const researchers = model.topics.reduce((n, t) => n + t.parts.length, 0);
  switch (focus) {
    case "queued":
      return "Starting";
    case "search":
      return "Searching the library";
    case "plan":
      return "Planning the research";
    case "read":
      return researchers > 1 ? `Reading the library: ${researchers} researchers at once` : "Reading the library";
    case "write":
      return model.writers && model.writers.length > 1 ? `Writing the draft: ${model.writers.length} writers at once` : "Writing the draft";
    case "check":
      return "Checking every quote";
    case "done":
      return "The draft is ready";
    default: {
      const at = (["write", "check", "read", "plan", "search"] as StageName[]).find((n) => model.stages[n].state === "working");
      return at ? `Stopped while ${STOPPED_WHILE[at]}` : "Stopped";
    }
  }
}

/** What a researcher (or a topic) did last: a quote found (its real words), or what it read or searched. */
export type Last = { kind: "finding"; quote: string; citation: string; time: string } | { kind: "read" | "search"; text: string; time: string } | null;

export interface TopicView {
  name: string;
  parts: Part[];
  /** Each researcher with what it did last. */
  rows: { part: Part; last: Last }[];
  state: MarkState;
  read: number;
  found: number;
  last: Last;
}

const DOING = new Set(["finding", "read", "search"]);

export function topicViews(model: RunModel, status: RunStatus): TopicView[] {
  const activity = status.activity ?? [];
  const lastBy = new Map<string, Activity>();
  for (const a of activity) if (DOING.has(a.kind)) lastBy.set(a.who, a);
  const said = (p: Part): Last => {
    const a = lastBy.get(p.angle);
    if (a) return lastOf(a);
    return p.now ? { kind: "read", text: p.now, time: "" } : null;
  };
  return model.topics.map((t) => {
    const rows = t.parts.map((part) => ({ part, last: said(part) }));
    const working = t.parts.some((p) => p.state === "working");
    const state: MarkState = working ? "working" : t.parts.every((p) => p.state === "waiting") ? "waiting" : t.parts.every((p) => p.state === "failed") ? "failed" : "done";
    const last = rows
      .map((r) => r.last)
      .filter((l): l is NonNullable<Last> => l !== null)
      .sort((a, b) => (a.time < b.time ? -1 : a.time > b.time ? 1 : 0))
      .at(-1) ?? null;
    return {
      name: t.name,
      parts: t.parts,
      rows,
      state,
      read: t.parts.reduce((n, p) => n + p.read, 0),
      found: t.parts.reduce((n, p) => n + p.found, 0),
      last,
    };
  });
}

function lastOf(a: Activity): Last {
  if (a.kind === "finding" && a.quote) return { kind: "finding", quote: a.quote, citation: a.citation ?? "", time: a.time };
  return { kind: a.kind === "search" ? "search" : "read", text: a.text, time: a.time };
}

/** The latest of a kind of thing the run did, said by one of the given names. */
export function latest(status: RunStatus, kind: Activity["kind"], who: string[]): Activity | null {
  const activity = status.activity ?? [];
  for (let i = activity.length - 1; i >= 0; i--) if (activity[i].kind === kind && who.includes(activity[i].who)) return activity[i];
  return null;
}

/** Each written section's title and the start of its first part, for the draft column. */
export function previews(draft: Draft | null): Map<number, { title: string; first: string }> {
  const out = new Map<number, { title: string; first: string }>();
  for (const s of draft?.sections ?? []) {
    const first = s.blocks.find((b) => b.text.trim())?.text ?? "";
    out.set(s.number, { title: s.title || TEMPLATE[s.number - 1], first: first.replace(/\s+/g, " ").trim() });
  }
  return out;
}

const series = (ns: number[]) => (ns.length === 1 ? `${ns[0]}` : `${ns.slice(0, -1).join(", ")} and ${ns[ns.length - 1]}`);
export const sectionsWords = (ns: number[]) => `${ns.length === 1 ? "Section" : "Sections"} ${series(ns)}`;
