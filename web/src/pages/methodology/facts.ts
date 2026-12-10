// What the Methodology page says that is not drawn: the library counted from GET /library (the Library page counts
// it with the same function, so the two pages cannot disagree), and the two modes and their measurements on the
// default setup. The measurements are from the test drafts of 28 November 2026
// (app/eval/RESULTS.md: "The present setup on all 19 requests" and the round 4 table; the two live drafts
// are in docs/HANDOVER.md). Each figure keeps the number of drafts it rests on.
import type { Jurisdiction, Library, SourceStatus } from "../../api/types";

export interface Count {
  label: string;
  sources: number;
  sections: number;
}

export interface LibraryFacts {
  sources: number;
  sections: number;
  /** By kind of source, most sections first. */
  kinds: Count[];
  /** "Federal 130", "Mississippi 92", "MDRS 15". */
  origin: { label: string; n: number }[];
  /** "In force 188", "Not confirmed 32", "Older edition 11", "Other 6". */
  status: { label: string; n: number }[];
  unconfirmed: number;
  /** By origin, in ORIGINS' order, each origin held with its sources and sections. */
  origins: { key: Jurisdiction; label: string; sources: number; sections: number }[];
  /** By standing, in STANDINGS' order, each standing held: the statuses one by one. */
  standings: { status: SourceStatus; n: number }[];
}

const KIND: Record<string, string> = {
  guidance: "Guidance",
  rule: "Rules",
  law: "Laws",
  standard: "Standards",
  practice: "MDRS working papers",
  template: "Template and example manual",
  manual: "Template and example manual",
};

const ORIGIN: Record<string, string> = { federal: "Federal", mississippi: "Mississippi", mdrs: "MDRS", professional: "Professional" };

/** Where sources come from, in the order both pages show them. */
export const ORIGINS = Object.keys(ORIGIN) as Jurisdiction[];

/** A source's standing, in the order both pages show it. */
export const STANDINGS: SourceStatus[] = ["in_force", "unknown", "old_edition", "proposed", "repealed", "synthetic"];

export const originLabel = (key: string): string => ORIGIN[key] ?? "Other";

const STATUS: Partial<Record<SourceStatus, string>> = { in_force: "In force", unknown: "Not confirmed", old_edition: "Older edition" };
const COARSE = ["In force", "Not confirmed", "Older edition", "Other"];

const rank = (order: readonly string[], key: string) => order.indexOf(key) + 1 || 99;

/** Equal labels added together, in the order they first come. */
function merge(rows: { label: string; n: number }[]): { label: string; n: number }[] {
  const counts = new Map<string, number>();
  for (const r of rows) counts.set(r.label, (counts.get(r.label) ?? 0) + r.n);
  return [...counts].map(([label, n]) => ({ label, n }));
}

/** The library as the page counts it, from GET /library. */
export function libraryFacts(library: Library): LibraryFacts {
  const kinds = new Map<string, Count>();
  const origins = new Map<Jurisdiction, LibraryFacts["origins"][number]>();
  const standings = new Map<SourceStatus, number>();
  for (const s of library.sources) {
    const label = KIND[s.kind] ?? "Other";
    const kind = kinds.get(label) ?? { label, sources: 0, sections: 0 };
    const origin = origins.get(s.jurisdiction) ?? { key: s.jurisdiction, label: originLabel(s.jurisdiction), sources: 0, sections: 0 };
    for (const row of [kind, origin]) {
      row.sources += 1;
      row.sections += s.section_count;
    }
    kinds.set(label, kind);
    origins.set(s.jurisdiction, origin);
    standings.set(s.status, (standings.get(s.status) ?? 0) + 1);
  }
  const byOrigin = [...origins.values()].sort((a, b) => rank(ORIGINS, a.key) - rank(ORIGINS, b.key) || b.sources - a.sources);
  const byStanding = [...standings].map(([status, n]) => ({ status, n })).sort((a, b) => rank(STANDINGS, a.status) - rank(STANDINGS, b.status) || b.n - a.n);
  return {
    sources: library.sources.length,
    sections: library.sources.reduce((n, s) => n + s.section_count, 0),
    kinds: [...kinds.values()].sort((a, b) => b.sections - a.sections || b.sources - a.sources),
    origin: merge(byOrigin.map((o) => ({ label: o.label, n: o.sources }))),
    // The coarser count the Methodology page gives: what is not in force, not confirmed or older is "Other".
    status: merge(byStanding.map((s) => ({ label: STATUS[s.status] ?? "Other", n: s.n }))).sort((a, b) => rank(COARSE, a.label) - rank(COARSE, b.label)),
    unconfirmed: standings.get("unknown") ?? 0,
    origins: byOrigin,
    standings: byStanding,
  };
}

/** Who does each step in the two modes, on the default setup (core/modes.py SETUPS and RECIPES). */
export const MODE_ROWS: { step: string; professional: string; expert: string }[] = [
  { step: "Plans", professional: "Haiku 5.5", expert: "Sonnet 5.5" },
  { step: "Reads the sources", professional: "Haiku 5.5", expert: "Haiku 5.5" },
  { step: "Writes", professional: "Haiku 5.5", expert: "Sonnet 5.5" },
  { step: "Edits, checks claims", professional: "Haiku 5.5", expert: "Sonnet 5.5" },
  { step: "For", professional: "Everyday use", expert: "Complex procedures" },
];

export interface Measure {
  label: string;
  /** The figure, then the drafts it rests on. */
  professional: [string, string];
  expert: [string, string];
}

/** Only what the test files hold. Professional: the 19 test requests (the 17 procedures and 2 requests with answer
 * keys, `hf`). Expert: one round 4 draft (`msw1`) and one live draft (`lx1`), both on a request with an answer key.
 * The quotes checked again are one live draft of each mode (`lp1`, `lx1`). */
export const MEASURED: Measure[] = [
  { label: "Test drafts", professional: ["19", "17 procedures, 2 test requests"], expert: ["2", "2 test requests"] },
  { label: "Ended ready", professional: ["19 of 19", ""], expert: ["2 of 2", ""] },
  { label: "Draft ready", professional: ["113 s", "median, 19 drafts"], expert: ["84 s, 88 s", "2 drafts"] },
  { label: "First section on screen", professional: ["60 s", "median, 19 drafts"], expert: ["72 s", "1 draft"] },
  { label: "Cost a draft", professional: ["0.07 USD", "median, 19 drafts"], expert: ["0.53, 0.51 USD", "2 drafts"] },
  { label: "Answer-key laws included", professional: ["91%, 93%", "2 drafts"], expert: ["100%, 96%", "2 drafts"] },
  { label: "Faults counted by code", professional: ["2.9 a draft", "mean, 19 drafts"], expert: ["0, 2", "2 drafts"] },
  { label: "Found quotes checked again", professional: ["163 of 163", "1 live draft"], expert: ["189 of 189", "1 live draft"] },
];
