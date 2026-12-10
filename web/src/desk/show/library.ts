// The library block: one tick for every section in the library, source after source, laid out once from
// GET /library. What the run read, where quotes were found and what the first searches reached are positions in
// it, from the status.
import type { LibrarySource, RunStatus } from "../../api/types";

export interface LibraryRow {
  source_id: string;
  sections: number;
}

/** Shelves, as staff would walk them: federal law, federal guidance, standards, state law, state rules, state
 * guidance, the agency's own papers. Within a shelf the library's own order is kept. */
function shelf(s: Pick<LibrarySource, "jurisdiction" | "kind">): number {
  const law = s.kind === "law";
  const rule = s.kind === "rule";
  if (s.jurisdiction === "federal") return law || rule ? 0 : 1;
  if (s.jurisdiction === "professional") return 2;
  if (s.jurisdiction === "mississippi") return law ? 3 : rule ? 4 : 5;
  return 6;
}

/** The library's sources in the order the block draws them, with any source the run touched that the library
 * does not list (a page saved during the run) at the end. */
export function libraryRows(library: LibrarySource[] | null, status: RunStatus | null): LibraryRow[] {
  const rows = (library ?? [])
    .map((s, i) => ({ s, i, k: shelf(s) }))
    .sort((a, b) => a.k - b.k || a.i - b.i)
    .map(({ s }) => ({ source_id: s.source_id, sections: Math.max(1, s.section_count) }));
  const known = new Set(rows.map((r) => r.source_id));
  for (const s of status?.sources ?? []) {
    if (!known.has(s.source_id)) {
      rows.push({ source_id: s.source_id, sections: Math.max(1, s.section_count, ...s.read.map((p) => p + 1), ...s.found.map((p) => p + 1)) });
      known.add(s.source_id);
    }
  }
  return rows;
}

export interface Layout {
  width: number;
  height: number;
  /** Distance between ticks along a row, and between rows. */
  pitch: number;
  row: number;
  /** Where each source's first tick is. */
  start: Map<string, number>;
  total: number;
}

const GAP = 2;

/** Ticks as large as the block allows: the pitch is the largest that lays every source in the space. */
export function layout(rows: LibraryRow[], width: number, height: number): Layout {
  const ticks = rows.reduce((n, r) => n + r.sections + GAP, 0);
  let pitch = 2;
  for (const p of [16, 14, 12, 10, 8, 7, 6, 5, 4, 3, 2]) {
    const perRow = Math.floor(width / p);
    const lines = Math.floor(height / (p * 3));
    if (perRow * lines >= ticks) {
      pitch = p;
      break;
    }
  }
  const start = new Map<string, number>();
  let i = 0;
  for (const r of rows) {
    start.set(r.source_id, i);
    i += r.sections + GAP;
  }
  return { width, height, pitch, row: pitch * 3, start, total: i };
}

export function tickAt(l: Layout, index: number): { x: number; y: number } {
  const perRow = Math.max(1, Math.floor(l.width / l.pitch));
  return { x: (index % perRow) * l.pitch, y: Math.floor(index / perRow) * l.row };
}

/** Each section ref the status places in its source: those the run has read or found a quote in. The library
 * does not list its sections, so a section the run has not touched has no known place. */
export function refPlaces(status: RunStatus | null): Map<string, { source_id: string; position: number }> {
  const out = new Map<string, { source_id: string; position: number }>();
  for (const s of status?.sources ?? []) {
    s.read_refs?.forEach((ref, i) => out.set(ref, { source_id: s.source_id, position: s.read[i] }));
    s.found_refs?.forEach((ref, i) => out.set(ref, { source_id: s.source_id, position: s.found[i] }));
  }
  return out;
}

/** The sections the first searches reached: every one the status lists, or, on runs saved before it listed them,
 * the one each search names. */
export function searchedRefs(status: RunStatus | null): string[] {
  if (status?.search_hits) return status.search_hits;
  return (status?.activity ?? []).filter((a) => a.kind === "search" && a.who === "TraceBright" && a.section_ref).map((a) => a.section_ref!);
}
