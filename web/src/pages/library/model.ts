// The Library page's arithmetic, apart from the page so it is tested on its own: each source's short name, the search,
// the filters and their counts, and the groups by origin. The figures at the top come from libraryFacts, the function
// the Methodology page counts the library with.
import type { Jurisdiction, Library, LibrarySource, SourceStatus } from "../../api/types";
import { STATUS_WORDS } from "../../desk/light/Strips";
import { ORIGINS, originLabel } from "../methodology/facts";

export interface Row {
  source: LibrarySource;
  /** A short, citation-style name: "34 CFR Part 361", "Miss. Admin. Code, Title 32, Part 21". */
  name: string;
  /** The rest of the title, for the quieter line; empty when the name says it all. */
  rest: string;
  /** What the search looks through, in lower case. */
  hay: string;
}

// ---------------------------------------------------------------- the name

/** The title cut into its parts at top-level commas and semicolons, each part with the mark before it. */
function parts(title: string): { sep: string; text: string }[] {
  const out: { sep: string; text: string }[] = [];
  let depth = 0;
  let quoted = false;
  let sep = "";
  let start = 0;
  for (let i = 0; i < title.length; i++) {
    const c = title[i];
    if (c === '"') quoted = !quoted;
    else if (c === "(" || c === "[") depth += 1;
    else if (c === ")" || c === "]") depth = Math.max(0, depth - 1);
    else if ((c === "," || c === ";") && title[i + 1] === " " && depth === 0 && !quoted) {
      out.push({ sep, text: title.slice(start, i).trim() });
      sep = c;
      start = i + 2;
      i += 1;
    }
  }
  out.push({ sep, text: title.slice(start).trim() });
  return out.filter((p) => p.text);
}

const join = (list: { sep: string; text: string }[]) => list.map((p, i) => (i === 0 ? p.text : `${p.sep} ${p.text}`)).join("");

/** "Title 32", "Part 3 (…)", "Subpart P", "Chapter 65", "SUBCHAPTER I", "Report #348": a part of a citation. */
const CITATION = /^(?:[Tt]itle|[Pp]arts?|[Ss]ubpart|[Cc]hapter|[Ss]ubchapter|[Ss]ection|[Aa]rticle|[Rr]ule|[Aa]ppendix|[Rr]eport|TITLE|PART|SUBPART|CHAPTER|SUBCHAPTER|§)\s*#?(?:\d|[IVXL]+\b|[A-Z]\b)/;

/** The forms a lawyer would cite. */
const SHORT_FORMS: [RegExp, string][] = [
  [/^Mississippi Administrative Code\b/, "Miss. Admin. Code"],
  [/^Mississippi Code of 1972 Annotated\b/, "Miss. Code Ann."],
];

const words = (text: string) => text.split(/\s+/).filter(Boolean).length;

interface Part {
  sep: string;
  /** The part as a name gives it: "Part 304". */
  short: string;
  /** With its subject: "Part 304: Audit". */
  long: string;
  subject: string;
  /** What was in its brackets. */
  aside: string;
}

/** A part as it reads in a name: without its brackets, a file's slug as words, capitals as a heading, a citation with
 * its subject apart ("Part 304: Audit"). */
function trim(part: { sep: string; text: string }, first: boolean): Part {
  let out = part.text;
  const aside: string[] = [];
  if (first) for (const [from, to] of SHORT_FORMS) out = out.replace(from, to);
  out = out.replace(/\s+\(([^()]*(\([^()]*\))?[^()]*)\)/g, (_, inside: string) => {
    aside.push(inside.trim());
    return "";
  });
  const slug = out.match(/^part \d+-([a-z0-9-]+)(?::\s*(.+))?$/i);
  if (slug) out = slug[2] ?? slug[1].replace(/-/g, " ");
  out = out.replace(/^(TITLE|PART|SUBPART|CHAPTER|SUBCHAPTER|SECTION|APPENDIX)\b/, (w: string) => w.charAt(0) + w.slice(1).toLowerCase()).trim() || part.text;
  if (first || slug) out = out.charAt(0).toUpperCase() + out.slice(1);
  const subject = CITATION.test(out) ? out.match(/^([^:]+):\s+(.+)$/) : null;
  return { sep: part.sep, short: subject ? subject[1] : out, long: out, subject: subject ? subject[2] : "", aside: aside.filter(Boolean).join("; ") };
}

/** A series' short name: its quoted nickname ("Green Book") or its last acronym in brackets ("MAAPP", "POMS"). */
function seriesName(list: { text: string }[]): string | null {
  const text = list.map((p) => p.text).join(", ");
  const nickname = text.match(/\((?:the )?"([^"]+)"/);
  if (nickname) return nickname[1];
  const acronyms = [...text.matchAll(/\(([A-Z][A-Z0-9&]{1,7})\)/g)];
  return acronyms.length ? acronyms[acronyms.length - 1][1] : null;
}

const LONG = 64;

/** The parts as a name: each citation part alone, the last with its subject when that keeps the name short. */
function said(list: Part[], lead = ""): { text: string; kept: boolean } {
  const as = (keep: boolean) => [lead, ...list.map((p, i) => (i === 0 && !lead ? "" : `${i === 0 ? "," : p.sep} `) + (keep && i === list.length - 1 ? p.long : p.short))].join("");
  const long = as(true);
  return long.length <= LONG || long === as(false) ? { text: long, kept: true } : { text: as(false), kept: false };
}

/** Each source's short name and the rest of its title. A title in a series of three or more (the Mississippi Code,
 * POMS, the Green Book) is named by what sets it apart, after the series' short name; a citation keeps its parts
 * ("Title 32, Part 21"). Code, not a model: the same title always gets the same name. */
export function nameSources(sources: LibrarySource[]): Map<string, { name: string; rest: string }> {
  const all = sources.map((s) => parts(s.title).map((p) => p.text));
  const shared = (lead: string[]) => all.filter((p) => lead.every((t, i) => p[i] === t)).length;
  const names = new Map<string, { name: string; rest: string }>();
  for (const source of sources) {
    const list = parts(source.title);
    const texts = list.map((p) => p.text);
    // The leading parts three or more titles share.
    let series = 0;
    while (series < list.length - 1 && shared(texts.slice(0, series + 1)) >= 3) series += 1;
    let end = series === 0 && list.length > 1 && words(texts[0]) <= 3 && !/\d/.test(texts[0]) ? 2 : series + 1;
    while (end < list.length && CITATION.test(texts[end])) end += 1;
    const head = list.slice(0, end).map((p, i) => trim(p, i === 0));
    let name = said(head);
    let rest = list.slice(end);
    const short = series > 0 ? seriesName(list.slice(0, series)) : null;
    if (short || (series > 0 && name.text.length > LONG)) {
      // Named by what sets it apart; the series is said in full on the quieter line.
      name = said(head.slice(series), short ?? head[0].short);
      rest = [...list.slice(0, series), ...rest];
    }
    const last = head[head.length - 1];
    names.set(source.source_id, { name: name.text, rest: [name.kept ? "" : last.subject, last.aside, join(rest)].filter(Boolean).join(", ") });
  }
  return names;
}

// ---------------------------------------------------------------- rows, search, filters, groups

const KIND_WORDS: Record<string, string> = {
  law: "Law",
  rule: "Rule",
  guidance: "Guidance",
  standard: "Standard",
  practice: "MDRS working paper",
  manual: "Manual",
  template: "Template",
};

export const kindWord = (kind: string): string => KIND_WORDS[kind] ?? "Other";

/** Every source as a row, in the route's order. */
export function rowsOf(library: Library): Row[] {
  const names = nameSources(library.sources);
  return library.sources.map((source) => {
    const { name, rest } = names.get(source.source_id)!;
    const words = [source.title, source.source_id, name, ...firstSections(source.covers).headings, STATUS_WORDS[source.status], originLabel(source.jurisdiction), kindWord(source.kind)].join(" ");
    const hay = ` ${words.toLowerCase().replace(/[\s,;:()"“”'’§]+/g, " ")} `;
    // Each word also in its pieces, so "based" finds "Community-Based" and "65" finds "ms-code-25-65".
    return { source, name, rest, hay: `${hay}${hay.replace(/[-/.]+/g, " ")}` };
  });
}

const QUERY_MARKS = /[\s,;:()"“”'’§]+/g;

/** The words typed, each the start of a word in the row. A section's number finds its source: "34 CFR 361.45" finds
 * 34 CFR Part 361, "25-65-3" finds Chapter 25-65. */
export function matches(row: Row, query: string): boolean {
  const tokens = query.toLowerCase().replace(QUERY_MARKS, " ").split(" ").filter(Boolean);
  return tokens.every((t) => row.hay.includes(` ${t}`) || (/^\d[\d.-]*[.-]\d+$/.test(t) && row.hay.includes(` ${t.replace(/[.-]\d+$/, "")}`)));
}

export interface Filters {
  query: string;
  origin: Jurisdiction | null;
  standing: SourceStatus | null;
}

export const NO_FILTERS: Filters = { query: "", origin: null, standing: null };

export const filtering = (f: Filters) => Boolean(f.query.trim() || f.origin || f.standing);

const pass = (row: Row, f: Filters, skip?: "origin" | "standing") =>
  (skip === "origin" || !f.origin || row.source.jurisdiction === f.origin) &&
  (skip === "standing" || !f.standing || row.source.status === f.standing) &&
  matches(row, f.query.trim());

export function shown(rows: Row[], f: Filters): Row[] {
  return rows.filter((r) => pass(r, f));
}

/** What each choice of a filter would show, given the words typed and the other filter. */
export function choices(rows: Row[], f: Filters): { origin: Map<string, number>; standing: Map<string, number>; anyOrigin: number; anyStanding: number } {
  const origin = new Map<string, number>();
  const standing = new Map<string, number>();
  let anyOrigin = 0;
  let anyStanding = 0;
  for (const r of rows) {
    if (pass(r, f, "origin")) {
      anyOrigin += 1;
      origin.set(r.source.jurisdiction, (origin.get(r.source.jurisdiction) ?? 0) + 1);
    }
    if (pass(r, f, "standing")) {
      anyStanding += 1;
      standing.set(r.source.status, (standing.get(r.source.status) ?? 0) + 1);
    }
  }
  return { origin, standing, anyOrigin, anyStanding };
}

export interface Group {
  key: string;
  label: string;
  rows: Row[];
}

/** The rows by origin (Federal, Mississippi, MDRS), each by name; an origin with no row shown is left out. */
export function groupsOf(rows: Row[]): Group[] {
  const by = new Map<string, Row[]>();
  for (const r of rows) by.set(r.source.jurisdiction, [...(by.get(r.source.jurisdiction) ?? []), r]);
  const rank = (k: string) => (ORIGINS as string[]).indexOf(k) + 1 || 99;
  return [...by]
    .sort(([a], [b]) => rank(a) - rank(b))
    .map(([key, list]) => ({ key, label: originLabel(key), rows: list.sort((a, b) => a.name.localeCompare(b.name, "en", { numeric: true })) }));
}

/** "Purpose; Definitions; Records; and 46 more" as its headings and the number left. */
export function firstSections(covers: string): { headings: string[]; more: number } {
  const list = covers.split("; ").map((h) => h.trim()).filter(Boolean);
  const tail = list.length ? list[list.length - 1].match(/^and (\d+) more$/) : null;
  if (tail) list.pop();
  return { headings: list, more: tail ? Number(tail[1]) : 0 };
}
