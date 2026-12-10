// What the Drafts page and a procedure's history say about each draft, from what the server gives: the procedure it
// was started for (or "Own requests"), the mode it was made in, a version's name, and the day it was started.
import { clockTime, dayLabel, shortDate } from "../api/messages";
import type { Procedures, RunState, RunSummary } from "../api/types";
import { currentModeId, modeName } from "./modes";

export const OWN_REQUESTS = "Own requests";

export interface DraftGroup<T> {
  /** The procedure's id, or "" for own requests. */
  key: string;
  /** The procedure's name, or "Own requests". */
  name: string;
  /** The procedure's division; "" for own requests. */
  division: string;
  rows: T[];
}

/** The drafts by procedure: the procedures in the board's order, division by division, each with its drafts newest
 * first; then own requests. A draft started for no procedure, or for one no longer on the list, is an own request.
 * A procedure with no draft shown has no group. */
export function byProcedure<T extends Pick<RunSummary, "procedure_id" | "started">>(rows: T[], procedures: Procedures | null): DraftGroup<T>[] {
  const newest = [...rows].sort((a, b) => b.started.localeCompare(a.started));
  const groups: DraftGroup<T>[] = [];
  const placed = new Set<T>();
  for (const d of procedures?.divisions ?? []) {
    for (const p of d.procedures) {
      const mine = newest.filter((r) => r.procedure_id === p.procedure_id);
      mine.forEach((r) => placed.add(r));
      if (mine.length) groups.push({ key: p.procedure_id, name: p.name, division: d.name, rows: mine });
    }
  }
  const own = newest.filter((r) => !placed.has(r));
  if (own.length) groups.push({ key: "", name: OWN_REQUESTS, division: "", rows: own });
  return groups;
}

/** The mode a draft was made in, by name, as the server recorded it (an older id read as today's); nothing when it
 * was not recorded. */
export function modeOfRun(run: { mode?: string | null }): string {
  return run.mode ? (modeName(currentModeId(run.mode)) ?? "") : "";
}

/** A version by what it is and its date: "Finalized Nov 28, 2026", "Draft Dec 2, 2026". */
export function versionName(d: { state: RunState; finalized?: string | null; started: string }): string {
  if (d.state === "finalized" && d.finalized) return `Finalized ${shortDate(d.finalized)}`;
  return `Draft ${shortDate(d.started)}`;
}

const WEEKDAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];

const dayStart = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();

/** "Today", "Yesterday", the weekday within the last week, otherwise the date. */
export function dayHeading(iso: string, now = new Date()): string {
  const d = new Date(iso);
  const days = Math.round((dayStart(now) - dayStart(d)) / 86_400_000);
  if (days === 0) return "Today";
  if (days === 1) return "Yesterday";
  if (days > 1 && days < 7) return WEEKDAYS[d.getDay()];
  return shortDate(iso);
}

/** When a draft was started, in a few words: "Today 3:05 pm", "Tue 9:10 am", or the date when older. */
export function startedWhen(iso: string, now = new Date()): string {
  const day = dayLabel(iso, now);
  return /\d{4}$/.test(day) ? day : `${day} ${clockTime(iso)}`;
}

/** Whether every word typed is found in what the row shows. */
export function matches(words: string[], query: string): boolean {
  const wanted = query.toLowerCase().split(/\s+/).filter(Boolean);
  const text = words.join(" ").toLowerCase();
  return wanted.every((w) => text.includes(w));
}
