// Sample mode only: a run that works the way the engine's live contract says, from the sample files.
// Everything it reports is worked out from the sample draft and the stored sample sections: what was read,
// which quotes were found (each one is in its section word for word), which sections are written and checked.
// The run is a pure function of the time since it started, so it survives a reload and a faked clock.
import type { Activity, Draft, Flag, ResearcherStatus, Review, RunState, RunStatus, Section, SourceProgress, SourceStatus, Stage, Timeline, WriterStatus } from "./types";

/** How long the sample run takes at speed 1, which is also what it reports as usual. */
export const TYPICAL_SECONDS = 90;
const KEPT = 60;

interface CatalogueSource {
  title: string;
  status: SourceStatus;
  /** Every section the sample library lists for the source, in the library's order. */
  sections: string[];
}

/** The sample library's sources and the order of their sections. Only some have stored text in the sample. */
export const CATALOGUE: Record<string, CatalogueSource> = {
  "34-cfr-361": {
    title: "34 CFR Part 361",
    status: "in_force",
    sections: [
      "361.1", "361.2", "361.3", "361.4", "361.5", "361.10", "361.11", "361.12", "361.13", "361.15", "361.16", "361.17",
      "361.18", "361.19", "361.20", "361.21", "361.22", "361.23", "361.24", "361.25", "361.26", "361.27", "361.29",
      "361.30", "361.31", "361.32", "361.34", "361.35", "361.36", "361.37", "361.38", "361.40", "361.41", "361.42",
      "361.43", "361.44", "361.45", "361.46", "361.47", "361.48", "361.49", "361.50", "361.51", "361.52", "361.53",
      "361.54", "361.55", "361.56", "361.57",
    ],
  },
  "ms-code-25-65": {
    title: "Miss. Code, Ch. 25-65",
    status: "old_edition",
    sections: ["25-65-1", "25-65-3", "25-65-5", "25-65-7", "25-65-9", "25-65-11", "25-65-13", "25-65-15", "25-65-17", "25-65-19", "25-65-21", "25-65-23"],
  },
  "ms-admin-code-32-21": {
    title: "Title 32, Part 21",
    status: "unknown",
    sections: [
      "1.1.1", "1.1.2", "1.1.3", "1.1.4", "1.1.5", "1.1.6", "1.1.7", "1.1.8", "1.2.1", "1.2.2", "1.2.3", "1.2.4", "1.3.1",
      "1.3.2", "1.3.3", "1.4.1", "1.4.2", "1.4.3", "1.5.1", "1.5.2", "1.6.1", "1.6.2",
    ],
  },
  "crm-synthetic": {
    title: "Case Review Manual",
    status: "synthetic",
    sections: ["CRM-1.1", "CRM-1.2", "CRM-2.1", "CRM-2.2", "CRM-3.1", "CRM-3.2", "CRM-3.3", "CRM-4.1", "CRM-5.1", "CRM-5.2", "CRM-6.1", "CRM-6.2", "Scoring"],
  },
};

/** The sections each of the first searches reached (the library's searches, one a kind of source). */
const SEARCH_HITS: string[][] = [
  ["34-cfr-361#361.41", "34-cfr-361#361.42", "34-cfr-361#361.45", "34-cfr-361#361.47"],
  ["34-cfr-361#361.12", "34-cfr-361#361.43", "34-cfr-361#361.46", "34-cfr-361#361.56", "34-cfr-361#361.57"],
  ["ms-admin-code-32-21#1.1.2", "ms-admin-code-32-21#1.1.4", "ms-admin-code-32-21#1.3.1", "ms-admin-code-32-21#1.5.2"],
  ["ms-code-25-65#25-65-3", "ms-code-25-65#25-65-9", "ms-code-25-65#25-65-11"],
  ["crm-synthetic#CRM-1.1", "crm-synthetic#CRM-2.1", "crm-synthetic#CRM-3.2", "crm-synthetic#CRM-5.1", "crm-synthetic#Scoring"],
  ["34-cfr-361#361.5", "crm-synthetic#CRM-6.1", "ms-code-25-65#25-65-5"],
];

/** "fail": when the run stops, while writing, after its first sections were written and checked. */
const FAIL_AT = 58;

/** "lost": the researcher that stops, and when. */
const LOST = "Mississippi rules and code (2 of 2)";
const LOST_AT = 22.2;

/** How many quotes code refuses from each researcher, by its place in the list; they are refused as it hands in. */
const REFUSED = [1, 0, 2, 0, 1, 1, 0, 3];

/** Public headings of the sections the sample run reads without quoting, which have no stored text here. */
const READ_ONLY: Record<string, string> = {
  "34-cfr-361#361.5": "34 CFR 361.5 (Applicable definitions)",
  "34-cfr-361#361.44": "34 CFR 361.44 (Closure without eligibility determination)",
  "34-cfr-361#361.46": "34 CFR 361.46 (Content of the individualized plan for employment)",
  "34-cfr-361#361.52": "34 CFR 361.52 (Informed choice)",
  "34-cfr-361#361.57": "34 CFR 361.57 (Review of determinations made by designated State unit personnel)",
  "ms-admin-code-32-21#1.1.2": "Miss. Admin. Code, Title 32, Part 21, Rule 1.1.2 (Informed Choice)",
};

export const ANGLES = {
  F: "Federal VR case requirements (34 CFR 361)",
  M: "Mississippi rules and code",
  A: "Audit independence and the case review manual",
} as const;

/** Like the engine, a broad topic is read in parts at once: "Federal VR case requirements (2 of 3)". */
const PARTS: Record<keyof typeof ANGLES, { of: number; part: (ref: string | null) => number }> = {
  F: { of: 3, part: (ref) => (ref && /#361\.(4[3-5])$/.test(ref) ? 2 : ref && /#361\.(4[6-9]|5\d|12)$/.test(ref) ? 3 : 1) },
  M: { of: 2, part: (ref) => (ref && /#25-65-9$/.test(ref) ? 2 : 1) },
  A: { of: 3, part: (ref) => (ref && /#CRM-3/.test(ref) ? 2 : ref && /#(CRM-[4-6]|Scoring)/.test(ref) ? 3 : 1) },
};
const topicName = (who: keyof typeof ANGLES) => ANGLES[who].replace(/ \(34 CFR 361\)$/, "");

/** The six writers, as the engine groups the sections. Section 3 is built by code from the others. */
export const WRITERS: { name: string; sections: number[] }[] = [
  { name: "Title, purpose and review types", sections: [1, 2, 6] },
  { name: "Roles and standards", sections: [4, 5] },
  { name: "Procedure", sections: [7] },
  { name: "Escalation and reporting", sections: [8, 9] },
  { name: "Training and records", sections: [10, 11] },
  { name: "For staff review", sections: [12] },
];
type Who = keyof typeof ANGLES | "Lead" | "Writer" | "TraceBright";

type Step =
  | [number, "state", RunState]
  | [number, Who, "plan" | "search" | "notice", string]
  | [number, Who, "read" | "finding", string]
  | [number, Who, "done"]
  | [number, "writers"]
  | [number, "checking", number]
  | [number, "back", number]
  | [number, "group", number]
  | [number, "section", number];

// Seconds at speed 1. Six writers write their groups of sections at once; section 3 (built by code from the
// others) and section 12 come last.
const TIMELINE: Step[] = [
  [0.4, "state", "planning"],
  [0.5, "TraceBright", "plan", "Started on the request"],
  [0.8, "TraceBright", "search", 'Searched the library for "routine case review": 9 sections matched'],
  [1.0, "TraceBright", "search", 'Searched the library for "vocational rehabilitation case file": 14 sections matched'],
  [1.2, "TraceBright", "search", 'Searched the library for "eligibility and service timelines": 11 sections matched'],
  [1.4, "TraceBright", "search", 'Searched the library for "internal audit independence": 4 sections matched'],
  [1.6, "TraceBright", "search", 'Searched the library for "case review manual": 13 sections matched'],
  [1.8, "TraceBright", "search", "Searched the library for this request: 23 sections matched"],
  [2.4, "Lead", "plan", "Planned 3 lines of research: federal VR case rules, Mississippi rules and code, audit independence"],
  [2.5, "state", "researching"],
  [2.9, "F", "search", 'Searched the library for "VR case review requirements": 14 sections matched'],
  [3.2, "M", "search", 'Searched the library for "Mississippi case file and audit rules": 9 sections matched'],
  [3.5, "A", "search", 'Searched the library for "audit independence and case review manual": 13 sections matched'],
  [4.6, "F", "read", "34-cfr-361#361.5"],
  [5.4, "A", "read", "crm-synthetic#CRM-1.1"],
  [6.0, "A", "finding", "crm-synthetic#CRM-1.1"],
  [6.8, "M", "read", "ms-code-25-65#25-65-3"],
  [7.4, "F", "read", "34-cfr-361#361.41"],
  [8.2, "F", "finding", "34-cfr-361#361.41"],
  [8.8, "A", "read", "crm-synthetic#CRM-1.2"],
  [9.3, "A", "finding", "crm-synthetic#CRM-1.2"],
  [9.9, "M", "finding", "ms-code-25-65#25-65-3"],
  [10.6, "F", "finding", "34-cfr-361#361.41"],
  [11.2, "TraceBright", "notice", "www.sos.ms.gov did not respond. TraceBright used the copy saved on 2026-11-26."],
  [11.6, "F", "read", "34-cfr-361#361.42"],
  [12.3, "A", "read", "crm-synthetic#CRM-2.1"],
  [12.9, "F", "finding", "34-cfr-361#361.42"],
  [13.4, "A", "finding", "crm-synthetic#CRM-2.1"],
  [14.0, "M", "read", "ms-admin-code-32-21#1.1.4"],
  [14.8, "M", "finding", "ms-admin-code-32-21#1.1.4"],
  [15.3, "F", "read", "34-cfr-361#361.43"],
  [15.9, "A", "read", "crm-synthetic#CRM-2.2"],
  [16.4, "F", "finding", "34-cfr-361#361.43"],
  [16.9, "A", "finding", "crm-synthetic#CRM-2.2"],
  [17.5, "M", "read", "ms-admin-code-32-21#1.1.2"],
  [18.2, "F", "read", "34-cfr-361#361.44"],
  [18.8, "A", "read", "crm-synthetic#CRM-3.1"],
  [19.3, "A", "finding", "crm-synthetic#CRM-3.1"],
  [19.9, "F", "read", "34-cfr-361#361.45"],
  [20.5, "M", "read", "ms-code-25-65#25-65-9"],
  [21.2, "F", "finding", "34-cfr-361#361.45"],
  [21.9, "M", "finding", "ms-code-25-65#25-65-9"],
  [22.5, "A", "read", "crm-synthetic#CRM-3.2"],
  [23.0, "F", "finding", "34-cfr-361#361.45"],
  [23.6, "A", "finding", "crm-synthetic#CRM-3.2"],
  [24.4, "M", "search", 'Searched the library for "IIA Standard 1110 organizational independence": nothing matched'],
  [25.0, "M", "done"],
  [25.2, "F", "read", "34-cfr-361#361.46"],
  [25.9, "A", "read", "crm-synthetic#CRM-3.3"],
  [26.4, "A", "finding", "crm-synthetic#CRM-3.3"],
  [27.0, "F", "read", "34-cfr-361#361.47"],
  [27.6, "F", "finding", "34-cfr-361#361.47"],
  [28.6, "A", "read", "crm-synthetic#CRM-4.1"],
  [29.1, "F", "finding", "34-cfr-361#361.47"],
  [29.6, "A", "finding", "crm-synthetic#CRM-4.1"],
  [30.2, "F", "finding", "34-cfr-361#361.47"],
  [31.4, "A", "read", "crm-synthetic#CRM-5.1"],
  [31.9, "F", "finding", "34-cfr-361#361.47"],
  [32.4, "A", "finding", "crm-synthetic#CRM-5.1"],
  [33.0, "F", "read", "34-cfr-361#361.52"],
  [33.7, "A", "read", "crm-synthetic#CRM-5.2"],
  [34.6, "A", "finding", "crm-synthetic#CRM-5.2"],
  [35.3, "F", "read", "34-cfr-361#361.56"],
  [35.9, "A", "read", "crm-synthetic#CRM-6.1"],
  [36.4, "F", "finding", "34-cfr-361#361.56"],
  [36.9, "A", "finding", "crm-synthetic#CRM-6.1"],
  [37.5, "F", "finding", "34-cfr-361#361.56"],
  [38.0, "A", "read", "crm-synthetic#CRM-6.2"],
  [38.9, "A", "finding", "crm-synthetic#CRM-6.2"],
  [39.6, "F", "read", "34-cfr-361#361.12"],
  [40.2, "A", "read", "crm-synthetic#Scoring"],
  [40.8, "F", "finding", "34-cfr-361#361.12"],
  [41.4, "A", "finding", "crm-synthetic#Scoring"],
  [42.0, "F", "read", "34-cfr-361#361.57"],
  [42.8, "A", "done"],
  [44.5, "F", "done"],
  [45.0, "state", "writing"],
  [45.2, "writers"],
  [50.6, "checking", 0],
  [52.0, "group", 0],
  [53.4, "checking", 1],
  [54.2, "back", 1],
  [55.2, "checking", 1],
  [56.5, "group", 1],
  [60.0, "checking", 3],
  [61.5, "group", 3],
  [64.4, "checking", 4],
  [65.5, "group", 4],
  [66.4, "checking", 2],
  [67.3, "back", 2],
  [68.8, "checking", 2],
  [70.0, "group", 2],
  [73.0, "section", 3],
  [76.2, "checking", 5],
  [77.5, "group", 5],
  [78.5, "state", "checking"],
  [84.5, "state", "ready"],
];

/** Edge cases to watch. "many": 18 researchers, the topics read in six parts each. "lost": one researcher stops
 * and the run goes on. "clean": code refuses no quote. "old": a run saved before the run screen's fields (the
 * quotes refused, each researcher's sections, the searches' sections, the last read, the writers sent back). */
export type Variant = "slow" | "switch" | "fail" | "credit" | "credit-reading" | "many" | "lost" | "clean" | "old";

export interface Simulated {
  status: RunStatus;
  /** The sections ready so far while writing; the whole draft once ready; null before the first section. */
  draft: Draft | null;
}

export interface RunInput {
  runId: string;
  request: string;
  model: string;
  /** When the run started, in milliseconds. */
  started: number;
  /** 1 is about 90 seconds a run; 4 is about 22. */
  speed: number;
  now: number;
  /** The whole draft the run ends with. */
  draft: Draft;
  sectionOf: (ref: string) => Section | undefined;
  /** How many activities the status keeps (60 by contract; the timeline keeps all). */
  kept?: number;
  /** For watching the edge cases: a reading stage that stalls 30 seconds, a model that reaches its daily
   * limit and hands over, a run that stops while writing, and one that stops because the newer models' credit
   * has run out, as its writers start ("credit") or while it reads ("credit-reading"). */
  variant?: Variant | null;
  /** The mode the draft is made in, and the model each role uses in it. */
  mode?: string | null;
  setup?: { lead: string; researcher: string; writer: string } | null;
  /** The models used, as short names in display order, as the server gives them; absent on older runs. */
  modelNames?: string[] | null;
  /** What the run would cost at list prices; null for models with no listed price. 1.38 when not given. */
  cost?: number | null;
}

const iso = (ms: number) => new Date(ms).toISOString().replace(/\.\d{3}Z$/, "Z");

function short(text: string, limit: number): string {
  const one = text.split(/\s+/).join(" ").trim();
  if (one.length <= limit) return one;
  const cut = one.slice(0, limit - 3).replace(/\s+\S*$/, "").replace(/[ ,;:(]+$/, "");
  return `${cut}...`;
}

/** The first words of a quote, cut at a word, as the engine shortens quotes in the feed. */
function quoteStart(quote: string, limit = 200): string {
  const q = quote.trim();
  if (q.length <= limit) return q;
  return q.slice(0, limit + 1).replace(/\s+\S*$/, "").trimEnd().slice(0, limit);
}

function checkedText(checked: number, verified: number, where: string): string {
  if (!checked) return `No citations to check${where}`;
  if (verified === checked) return `Checked ${checked} citation${checked === 1 ? "" : "s"}${where}: every quote found word for word`;
  return `Checked ${checked} citations${where}: ${verified} found word for word, ${checked - verified} marked for staff`;
}

/** What the sample run has done by `now`. */
const READING_STARTS = 2.5;
const WRITING_STARTS = 45;
/** When a run on the newer models stops for want of credit: as the writers start, or while it reads. */
const CREDIT_STOP: Record<string, number> = { credit: 47, "credit-reading": 14 };
const OPUS_46 = "us.anthropic.claude-opus-4-6-v1";
const SONNET_46 = "us.anthropic.claude-sonnet-4-6";

export function simulate(input: RunInput): Simulated {
  const { draft, sectionOf } = input;
  const speed = input.speed > 0 ? input.speed : 1;
  const real = Math.max(0, (input.now - input.started) / 1000) * speed;
  // "slow": nothing happens from 20 to 50 seconds, then the run goes on where it was.
  const elapsed = input.variant === "slow" ? (real < 20 ? real : real < 50 ? 20 : real - 30) : real;
  const at = (t: number) => iso(input.started + (t * 1000) / speed);

  // Each distinct verified quote, by section, in the draft's order: a finding takes the next one unused.
  const quotes = new Map<string, { quote: string; label: string; point: string }[]>();
  for (const section of draft.sections) {
    for (const block of section.blocks) {
      for (const c of block.citations) {
        if (c.check !== "verified") continue;
        const list = quotes.get(c.section_ref) ?? [];
        if (!list.some((q) => q.quote === c.quote)) list.push({ quote: c.quote, label: c.label, point: block.text });
        quotes.set(c.section_ref, list);
      }
    }
  }
  const used = new Map<string, number>();

  let state: RunState = "queued";
  let updated = 0;
  const researchers: ResearcherStatus[] = [];
  const activity: Activity[] = [];
  const notices: RunStatus["notices"] = [];
  const sources: SourceProgress[] = [];
  const ready: number[] = [];
  let checked = 0;
  let verified = 0;
  let planned = false;
  const hits: string[] = [];

  // "many": each topic read in six parts at once, a section going to the part its name falls to.
  const many = input.variant === "many";
  const partsOf = (who: keyof typeof ANGLES) =>
    many ? { of: 6, part: (ref: string | null) => (ref ? 1 + ([...ref].reduce((h, c) => (h * 31 + c.charCodeAt(0)) % 997, 7) % 6) : 1) } : PARTS[who];
  const partName = (who: keyof typeof ANGLES, part: number) => `${topicName(who)} (${part} of ${partsOf(who).of})`;
  const nameOf = (who: Who, ref: string | null): string => (who in ANGLES ? partName(who as keyof typeof ANGLES, partsOf(who as keyof typeof ANGLES).part(ref)) : who);
  // When each part last worked, so it can be marked done then (a part's work ends before its topic's).
  const lastWork = new Map<string, number>();
  for (const step of TIMELINE) {
    if (step[1] in ANGLES && (step[2] === "read" || step[2] === "finding" || step[2] === "search")) {
      const ref = step[2] === "search" ? null : (step[3] as string);
      lastWork.set(partName(step[1] as keyof typeof ANGLES, partsOf(step[1] as keyof typeof ANGLES).part(ref)), step[0]);
    }
  }
  let writers: WriterStatus[] | undefined;
  const writerCites = (i: number) => draft.sections.filter((x) => WRITERS[i].sections.includes(x.number)).flatMap((x) => x.blocks).flatMap((b) => b.citations);
  const land = (t: number, n: number) => {
    const section = draft.sections.find((x) => x.number === n);
    ready.push(n);
    if (!section) return;
    const cites = section.blocks.flatMap((b) => b.citations);
    const ok = cites.filter((c) => c.check === "verified").length;
    checked += cites.length;
    verified += ok;
    if (n === 12) {
      const open = draft.flags.length;
      say(t - 0.6, "wrote", "Writer", `Wrote ${section.title}: ${open} item${open === 1 ? "" : "s"} for staff to decide`);
      say(t, "checked", "TraceBright", checkedText(checked, verified, " in the whole draft"));
    } else if (n === 3) {
      say(t - 0.4, "wrote", "TraceBright", `Built ${section.title} from what the other sections cite`);
      say(t, "checked", "TraceBright", checkedText(cites.length, ok, ` in ${section.title}`));
    } else {
      const blocks = section.blocks.length;
      say(t - 0.4, "wrote", "Writer", `Wrote ${section.title}: ${blocks} block${blocks === 1 ? "" : "s"}`);
      say(t, "checked", "TraceBright", checkedText(cites.length, ok, ` in ${section.title}`));
    }
  };
  const say = (t: number, kind: Activity["kind"], who: string, text: string, about: Partial<Activity> = {}) =>
    activity.push({ time: at(t), kind, who, text: short(text, 140), section_ref: null, source_id: null, citation: null, quote: null, ...about });
  const touch = (ref: string, found: boolean) => {
    const [sourceId, sectionId] = ref.split("#");
    const source = CATALOGUE[sourceId];
    const position = source ? source.sections.indexOf(sectionId) : -1;
    if (position < 0) return;
    let entry = sources.find((s) => s.source_id === sourceId);
    if (!entry) {
      entry = { source_id: sourceId, title: source.title, status: source.status, section_count: source.sections.length, read: [], found: [], found_refs: [], read_refs: [] };
      sources.push(entry);
    }
    if (!entry.read.includes(position)) {
      entry.read.push(position);
      entry.read_refs!.push(ref);
    }
    if (found && !entry.found.includes(position)) {
      entry.found.push(position);
      entry.found_refs!.push(ref);
    }
  };
  const citationOf = (ref: string) => {
    const section = sectionOf(ref);
    if (section) return { citation: section.citation, label: `${section.citation} (${section.heading})` };
    const label = READ_ONLY[ref] ?? ref;
    return { citation: label.replace(/\s*\([^()]*\)$/, ""), label };
  };

  const creditAt = input.variant ? (CREDIT_STOP[input.variant] ?? null) : null;
  const until = input.variant === "fail" ? Math.min(elapsed, FAIL_AT) : creditAt !== null ? Math.min(elapsed, creditAt) : elapsed;
  for (const step of TIMELINE) {
    const t = step[0];
    if (t > until) break;
    updated = t;
    if (input.variant === "lost" && t >= LOST_AT) {
      // One researcher stops; the others and the run go on.
      const x = researchers.find((r) => r.angle === LOST);
      if (x && x.state !== "failed") {
        x.state = "failed";
        x.ended = at(LOST_AT);
        x.note = "It stopped: the model did not answer, even on a second try.";
      }
    }
    for (const x of researchers) {
      const last = lastWork.get(x.angle);
      if (x.state === "working" && last !== undefined && t > last + 0.6) {
        x.state = "done";
        x.ended = at(last + 0.6);
      }
    }
    if (step[1] === "state") {
      state = step[2] as RunState;
      continue;
    }
    if (step[1] === "section") {
      land(t, step[2] as number);
      continue;
    }
    if (step[1] === "writers") {
      writers = WRITERS.map((w) => ({ name: w.name, sections: w.sections, state: "working", citations: 0, started: at(t), ended: null, returned: 0 }));
      say(t, "plan", "Lead", `Planned ${WRITERS.length} writers, each writing its sections at once`);
      continue;
    }
    if (step[1] === "checking") {
      const w = writers?.[step[2] as number];
      if (w) w.state = "checking";
      continue;
    }
    if (step[1] === "back") {
      // Code found problems in its sections and sent them back; the writer fixes them.
      const w = writers?.[step[2] as number];
      if (w) {
        w.state = "working";
        w.returned = (w.returned ?? 0) + 1;
      }
      continue;
    }
    if (step[1] === "group") {
      const i = step[2] as number;
      const w = writers?.[i];
      for (const n of WRITERS[i].sections) land(t, n);
      if (w) {
        w.state = "done";
        w.citations = writerCites(i).length;
        w.ended = at(t);
      }
      continue;
    }
    const who = step[1] as Who;
    const kind = step[2];
    const ref = kind === "read" || kind === "finding" ? (step[3] as string) : null;
    const name = nameOf(who, ref);
    if (kind === "plan" && who === "Lead" && !planned) {
      planned = true;
      for (const key of Object.keys(ANGLES) as (keyof typeof ANGLES)[]) {
        for (let part = 1; part <= partsOf(key).of; part++) {
          researchers.push({ angle: partName(key, part), state: "waiting", sections_read: 0, findings: 0, note: null, started: null, ended: null, refused: 0, read_refs: [], found_refs: [] });
        }
      }
    }
    if (kind === "done") {
      for (const x of researchers) {
        if (who in ANGLES && x.angle.startsWith(topicName(who as keyof typeof ANGLES)) && x.state !== "done" && x.state !== "failed") {
          x.state = "done";
          x.started = x.started ?? at(t);
          x.ended = at(t);
        }
      }
      continue;
    }
    const r = researchers.find((x) => x.angle === name);
    if (r && r.state === "failed") continue;
    if (r && r.state === "waiting") {
      r.state = "working";
      r.started = at(t);
    }
    if (kind === "read") {
      const ref = step[3] as string;
      const { citation, label } = citationOf(ref);
      say(t, "read", name, `Read ${label}`, { section_ref: ref, source_id: ref.split("#")[0], citation });
      if (r) {
        r.sections_read += 1;
        if (!r.read_refs!.includes(ref)) r.read_refs!.push(ref);
      }
      touch(ref, false);
    } else if (kind === "finding") {
      const ref = step[3] as string;
      const list = quotes.get(ref) ?? [];
      const n = used.get(ref) ?? 0;
      used.set(ref, n + 1);
      const q = list[Math.min(n, list.length - 1)];
      if (!q) continue;
      const { citation } = citationOf(ref);
      say(t, "finding", name, `${citation}: ${q.point}`, {
        section_ref: ref,
        source_id: ref.split("#")[0],
        citation: q.label.replace(/\s*\([^()]*[A-Za-z]{3,}[^()]*\)$/, ""),
        quote: quoteStart(q.quote),
      });
      if (r) {
        r.findings += 1;
        if (!r.found_refs!.includes(ref)) r.found_refs!.push(ref);
        // Code refuses some of what each researcher hands in, as it hands it in.
        const quota = input.variant === "clean" ? 0 : (REFUSED[researchers.indexOf(r) % REFUSED.length] ?? 0);
        r.refused = Math.min(quota, Math.ceil(r.findings / 3));
      }
      touch(ref, true);
    } else if (kind === "search" && who === "TraceBright") {
      const n = activity.filter((a) => a.kind === "search" && a.who === "TraceBright").length;
      for (const ref of SEARCH_HITS[n] ?? []) if (!hits.includes(ref)) hits.push(ref);
      say(t, "search", name, step[3] as string);
    } else if (kind === "notice") {
      const text = step[3] as string;
      notices.push({ time: at(t), level: "warning", message: text });
      say(t, "notice", "TraceBright", text);
    } else {
      say(t, kind as Activity["kind"], name, step[3] as string);
    }
  }

  // "switch": the run starts on Opus 4.6, which reaches its daily limit at 30 seconds; Sonnet 4.6 finishes it.
  // With a setup, each role has its own model: the lead's from the start, the researchers' once reading starts,
  // the writers' once writing starts; the model working now is the latest of them.
  const setup = input.variant === "switch" ? null : (input.setup ?? null);
  let model = input.variant === "switch" ? OPUS_46 : setup ? setup.lead : input.model;
  let models = [model];
  if (setup) {
    const add = (m: string) => {
      if (!models.includes(m)) models.push(m);
      model = m;
    };
    if (until >= READING_STARTS) add(setup.researcher);
    if (until >= WRITING_STARTS) add(setup.writer);
  }
  let error: RunStatus["error"] = null;
  if (input.variant === "switch" && elapsed >= 30) {
    const message = "Claude Opus 4.6 reached this account's daily limit, so Claude Sonnet 4.6 finished this draft.";
    notices.push({ time: at(30), level: "warning", message });
    say(30, "notice", "TraceBright", message);
    model = SONNET_46;
    models = [OPUS_46, SONNET_46];
  }
  if (input.variant === "fail" && elapsed >= FAIL_AT) {
    state = "failed";
    updated = FAIL_AT;
    error = {
      code: "stalled",
      message: "This draft stopped making progress and was closed. Nothing is lost: the research so far is saved. Try again.",
      saved: keptWords(ready),
      next_step: "Start the draft again. You do not need to re-enter the request.",
    };
    if (writers) for (const w of writers) if (w.state !== "done") w.state = "failed";
  }
  const outOfCredit = creditAt !== null && elapsed >= creditAt;
  if (outOfCredit) {
    state = "failed";
    updated = creditAt;
    // The short reason, as the server gives it; nothing more to say.
    error = { code: "out_of_credit", message: "OpenRouter credit has run out. Switch models in Settings.", saved: null, next_step: null };
    if (writers) for (const w of writers) if (w.state !== "done") w.state = "failed";
  }
  activity.sort((a, b) => a.time.localeCompare(b.time));
  // The five stages, from what has happened.
  const firstOf = (test: (a: Activity) => boolean) => activity.find(test)?.time ?? null;
  const searches = activity.filter((a) => a.kind === "search" && a.who === "TraceBright").length;
  const planTime = firstOf((a) => a.kind === "plan" && a.who === "Lead");
  const stage = (name: Stage["name"], started: string | null, ended: string | null, detail: string | null): Stage => ({
    name,
    state: ended ? "done" : started ? "working" : "waiting",
    started,
    ended,
    detail,
  });
  const readEnd = researchers.length && researchers.every((x) => x.state === "done" || x.state === "failed") ? researchers.map((x) => x.ended ?? "").sort().at(-1)! : null;
  const writeEnd = writers && writers.every((w) => w.state === "done") ? writers.map((w) => w.ended ?? "").sort().at(-1)! : null;
  const checkStart = writers?.some((w) => w.state === "checking" || w.state === "done") ? at(50.6) : null;
  const stages: Stage[] = [
    stage("search", firstOf((a) => a.kind === "search" && a.who === "TraceBright"), planTime, searches ? `${searches} ${searches === 1 ? "search" : "searches"}` : null),
    stage("plan", planTime ? at(2.2) : null, planTime, planTime ? "3 lines of research" : null),
    stage("read", researchers.some((x) => x.started) ? researchers.map((x) => x.started ?? "~").sort()[0] : null, readEnd, researchers.length ? `${researchers.length} researchers` : null),
    stage("write", writers ? writers[0].started : null, writeEnd, writers ? `${writers.length} writers` : null),
    stage("check", checkStart, state === "ready" ? at(84.5) : null, checkStart ? `${checked} ${checked === 1 ? "citation" : "citations"} checked` : null),
  ];
  // Researchers at work when the credit ran out stop there (after the stages, so reading stays the stage it
  // stopped in).
  if (outOfCredit) for (const x of researchers) if (x.state !== "done") x.state = "failed";
  // The estimate, split by role as the engine does, with the model that answered for each role.
  const cost = input.cost === undefined ? 1.38 : input.cost;
  const money = (share: number) => (cost === null ? null : Number((cost * share).toFixed(2)));
  const role = (share: number, who: string, tokens: Record<string, number>) => ({
    cost_usd: money(share),
    ...tokens,
    models: { [who]: { cost_usd: money(share), provider: /^openrouter\//.test(who) ? ("openrouter" as const) : ("aws" as const), ...tokens } },
  });
  const status: RunStatus = {
    run_id: input.runId,
    request: input.request,
    state,
    model: state === "queued" ? null : model,
    models: state === "queued" ? [] : models,
    ...(input.mode ? { mode: input.mode } : {}),
    ...(input.modelNames ? { model_names: input.modelNames } : {}),
    procedure_kind: planned ? "new" : null,
    researchers,
    notices,
    error,
    citations_checked: checked,
    citations_verified: verified,
    started: iso(input.started),
    updated: at(updated),
    typical_seconds: TYPICAL_SECONDS,
    sections_total: 12,
    sections_ready: ready,
    activity: activity.slice(-(input.kept ?? KEPT)),
    sources,
    stages,
    writers,
    // A made-up but realistic estimate, as the engine gives it once the run has ended.
    usage:
      state === "ready"
        ? {
            seconds: Number((84.5 / speed).toFixed(1)),
            cost_usd: cost,
            cost_basis: "list prices",
            tokens: { input: 214_000, output: 38_500, cache_read: 512_000, cache_write: 96_000 },
            by_role: {
              lead: role(0.065, setup?.lead ?? models[0], { input: 24_000, output: 1_200, cache_read: 0, cache_write: 0 }),
              researcher: role(0.536, setup?.researcher ?? models[0], { input: 3_100, output: 16_300, cache_read: 67_000, cache_write: 74_000 }),
              writer: role(0.399, setup?.writer ?? models.at(-1)!, { input: 3_200, output: 9_200, cache_read: 138_000, cache_write: 17_000 }),
            },
            models,
            ...(input.mode ? { mode: input.mode } : {}),
            ...(setup ? { asked: { ...setup } } : {}),
            assist_cost_usd: 0,
          }
        : null,
  };
  // The run screen's fields: the quotes found and refused so far, the searches' sections, the last read.
  const found = researchers.reduce((n, r) => n + r.findings, 0);
  const refused = researchers.reduce((n, r) => n + (r.refused ?? 0), 0);
  status.quotes_found = found;
  status.quotes_refused = refused;
  // Null until the first searches have all run, then fixed.
  status.search_hits = activity.filter((a) => a.kind === "search" && a.who === "TraceBright").length >= SEARCH_HITS.length ? hits : null;
  status.review = reviewAt(state, until);
  if (input.variant === "old") bare(status);
  const written = { ...draft, model, models, ...(input.mode ? { mode: input.mode } : {}), ...(input.modelNames ? { model_names: input.modelNames } : {}) };
  return { status, draft: state === "ready" ? written : partialDraft(written, ready) };
}

/** What a stopped run kept, as the engine says it. */
function keptWords(ready: number[]): string {
  const ns = [...ready].sort((a, b) => a - b);
  if (!ns.length) return "Saved: the research plan and the checked findings.";
  const list = ns.length === 1 ? `${ns[0]}` : `${ns.slice(0, -1).join(", ")} and ${ns[ns.length - 1]}`;
  return `Saved: the research plan and the checked findings. Section${ns.length > 1 ? "s" : ""} ${list} ${ns.length > 1 ? "were" : "was"} written and checked before the draft stopped, and can still be opened.`;
}

/** The last check: the claim check's parts as its batches return, then what it changed. */
function reviewAt(state: RunState, t: number): Review | null {
  if (state === "ready" || state === "finalized") {
    return { parts: 34, parts_checked: 34, editor: "done", parts_taken_out: 2, citations_taken_off: 1, items_raised: 1, items_dropped: 1 };
  }
  if (state !== "checking") return null;
  // The claim check's readers answer a batch at a time.
  const checked = t >= 83 ? 34 : t >= 81.5 ? 32 : t >= 80 ? 16 : 0;
  return { parts: 34, parts_checked: checked, editor: "reading", parts_taken_out: null, citations_taken_off: null, items_raised: null, items_dropped: null };
}

/** A status as runs saved before the run screen's fields keep it. */
export function bare(status: RunStatus): RunStatus {
  delete status.quotes_found;
  delete status.quotes_refused;
  delete status.search_hits;
  delete status.review;
  for (const r of status.researchers) {
    delete r.refused;
    delete r.read_refs;
    delete r.found_refs;
  }
  for (const w of status.writers ?? []) delete w.returned;
  return status;
}

/** The sections ready so far, in number order, with the flags that belong to them. */
export function partialDraft(draft: Draft, ready: number[]): Draft | null {
  if (ready.length === 0) return null;
  const sections = draft.sections.filter((s) => ready.includes(s.number));
  const blocks = new Set(sections.flatMap((s) => s.blocks.map((b) => b.block_id)));
  const flags: Flag[] = draft.flags.filter((f) => (f.block_id ? blocks.has(f.block_id) : ready.includes(12)));
  return { ...draft, sections, flags, state: "draft" };
}

/** How fast sample runs go: `?speed=4` on the page address, else VITE_SAMPLE_SPEED, else 1. */
export function sampleSpeed(): number {
  const fromAddress = typeof window !== "undefined" ? new URLSearchParams(window.location.search).get("speed") : null;
  const value = Number(fromAddress ?? import.meta.env.VITE_SAMPLE_SPEED ?? 1);
  return Number.isFinite(value) && value > 0 ? Math.min(value, 100) : 1;
}

/** The run's timeline, as the engine saves it: every activity, and the status at each moment it changed
 * (the first snapshot whole, later ones only the fields that changed). */
export function timeline(input: Omit<RunInput, "now">): Timeline {
  const speed = input.speed > 0 ? input.speed : 1;
  const times = Array.from(new Set([0, ...TIMELINE.map((step) => step[0])])).sort((a, b) => a - b);
  const at = (t: number) => input.started + (t * 1000) / speed;
  const snapshots: Timeline["snapshots"] = [];
  let before: Record<string, unknown> = {};
  for (const t of times) {
    const { status } = simulate({ ...input, now: at(t) });
    const { activity: _drop, ...rest } = status;
    void _drop;
    const changed: Record<string, unknown> = {};
    for (const [key, value] of Object.entries(rest)) if (JSON.stringify(before[key]) !== JSON.stringify(value)) changed[key] = value;
    before = rest;
    if (Object.keys(changed).length) snapshots.push({ t: Number((t / speed).toFixed(2)), status: changed as Partial<RunStatus> });
  }
  const end = simulate({ ...input, now: at(times[times.length - 1]), kept: Number.MAX_SAFE_INTEGER });
  return { run_id: input.runId, started: end.status.started, finished: end.status.updated, activity: end.status.activity ?? [], snapshots, draft: input.draft };
}
