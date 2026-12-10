// Sample mode: a stand-in for the backend that answers from the sample files in tests/fixtures. The files
// are read at build time and never changed. A run started here works the way the engine's live contract
// says (see simulator.ts): about 90 seconds at speed 1, faster with ?speed= on the page address.
import draftFile from "../../../tests/fixtures/draft-new-procedure.json";
import ready from "../../../tests/fixtures/status-ready.json";
import failed from "../../../tests/fixtures/status-failed.json";
import { pendingLessons } from "../lib/lessons";
import { openFlags } from "../lib/draft";
import { currentModeId } from "../lib/modes";
import { recheckEdits } from "../lib/recheck";
import { wordDocumentHtml } from "../lib/wordDocument";
import { shortDate } from "./messages";
import { sampleAdded, withSampleAdded } from "./sampleAdded";
import { CATALOGUE, sampleSpeed, simulate, timeline, type Variant } from "./simulator";
import type {
  AssistAnswer,
  Draft,
  Lesson,
  LessonView,
  Library,
  LibrarySource,
  LibrarySourceSections,
  ModelChoice,
  ModeId,
  RunMode,
  RunStatus,
  RunSummary,
  Section,
} from "./types";

const sectionFiles = import.meta.glob("../../../tests/fixtures/sections/*/*.json", {
  eager: true,
  import: "default",
}) as Record<string, Section>;

export const SAMPLE_KEY = "sample";
const STORE = "tracebright.samples.v1";
const OFFLINE = "tracebright.sample.offline";

const FIXTURE_DRAFT = draftFile as Draft;
const SEED_RUN = FIXTURE_DRAFT.run_id;
const SEED_FAILED = "sample-earlier-attempt";

export const SAMPLE_MODELS: ModelChoice[] = [
  { model_id: "us.anthropic.claude-opus-4-6-v1", label: "Claude Opus 4.6", rank: 3, default: false, provider: "aws" },
  { model_id: "us.anthropic.claude-sonnet-4-6", label: "Claude Sonnet 4.6", rank: 4, default: true, provider: "aws" },
  { model_id: "us.anthropic.claude-haiku-4-5-20251001-v1:0", label: "Claude Haiku 4.5", rank: 5, default: false, provider: "aws" },
];

// Made-up newer models for sample mode. Where they run is the provider field; the labels do not say it.
const NEWER_MODELS: ModelChoice[] = [
  { model_id: "openrouter/anthropic/claude-sonnet-5.5", label: "Claude Sonnet 5.5", rank: 1, default: false, provider: "openrouter" },
  { model_id: "openrouter/anthropic/claude-haiku-5.5", label: "Claude Haiku 5.5", rank: 2, default: false, provider: "openrouter" },
];

const [OPUS, SONNET, HAIKU] = SAMPLE_MODELS.map((m) => m.model_id);
const [NEW_SONNET, NEW_HAIKU] = NEWER_MODELS.map((m) => m.model_id);

type Where = "newer" | "aws";
type Setup = RunMode["setup"];
const setup = (lead: string, researcher: string, writer: string): Setup => ({ lead, researcher, writer });

/** The model each role uses, by mode, on the newer models and on the agency's AWS models. Made up. */
const SETUPS: Record<Where, Record<ModeId, Setup>> = {
  newer: { professional: setup(NEW_HAIKU, NEW_HAIKU, NEW_HAIKU), expert: setup(NEW_SONNET, NEW_HAIKU, NEW_SONNET) },
  aws: { professional: setup(SONNET, HAIKU, SONNET), expert: setup(OPUS, SONNET, OPUS) },
};
/** Rough cost and time of each mode, as the server measures them; made-up numbers in the range real drafts show. */
const ABOUT: Record<Where, Record<ModeId, [number, number]>> = {
  newer: { professional: [0.07, 100], expert: [0.53, 120] },
  aws: { professional: [0.74, 85], expert: [1.4, 90] },
};
/** What a sample run in each mode cost, at list prices. */
const RUN_COST: Record<Where, Record<ModeId, number>> = {
  newer: { professional: 0.07, expert: 0.52 },
  aws: { professional: 0.72, expert: 1.38 },
};

/** The modes in force, as the server gives them: Professional (the default) and Expert, on the newer models or,
 * with the switch in Settings, on the agency's AWS models. */
function sampleModes(newer: boolean): RunMode[] {
  const where: Where = newer ? "newer" : "aws";
  const mode = (id: ModeId, name: string, line: string): RunMode => ({
    id,
    name,
    line,
    default: id === "professional",
    setup: SETUPS[where][id],
    about_cost_usd: ABOUT[where][id][0],
    about_seconds: ABOUT[where][id][1],
  });
  return [mode("professional", "Professional", "Everyday use"), mode("expert", "Expert", "Complex procedures")];
}

/** The models of a setup as short names, each once, in the order the roles work: as the server gives them. */
function namesOf(s: Setup): string[] {
  const label = (id: string) => [...NEWER_MODELS, ...SAMPLE_MODELS].find((m) => m.model_id === id)?.label ?? id;
  return [...new Set([s.lead, s.researcher, s.writer].map((id) => label(id).replace(/^Claude\s+/, "")))];
}

// One made-up lesson, so the Lessons page and the MDRS practice chip can be seen.
const SAMPLE_LESSON: Lesson = {
  lesson_id: "lesson-sample-1",
  procedure: "Routine Case Review of OVR and OVRB Cases",
  block_id: "7.1",
  before:
    "The Director of Program Evaluation sets the sample parameters: [sample size — to be set]; [case statuses — to be set]; [period and districts — to be set]; [selection method — to be set].",
  after:
    "The Director of Program Evaluation sets the sample parameters: 6 files per counselor per quarter; [case statuses — to be set]; [period and districts — to be set]; [selection method — to be set].",
  staff_note: "Made-up example for sample mode.",
  date: "2026-11-24",
  run_id: "sample-earlier-draft",
  procedure_id: "case-review",
  where: "Step 7.1",
  cited: [],
  doubt: null,
  replaces: [],
};

const SOURCE_TITLES: Record<string, string> = {
  "34-cfr-361": "34 CFR Part 361, State Vocational Rehabilitation Services Program",
  "ms-code-25-65": "Mississippi Code, Title 25, Chapter 65, Internal Audit Act",
  "ms-admin-code-32-21": "Miss. Admin. Code, Title 32, Part 21, VR Policy and Resource Guide",
  "crm-synthetic": "Program Evaluation OVR/OVRB Case Review Manual (synthetic)",
};

const GAPS = [
  {
    topic: "Mississippi Code",
    text: "The three chapters held are the 2013 edition. Five more are wanted. The official site blocks automated download.",
  },
  {
    topic: "IIA standards full text",
    text: "Licensed for personal use only. Ask MDRS whether it holds a licence.",
  },
  {
    topic: "Which VR manual is in force",
    text: "Title 32 Part 10 was adopted 8/1/2022 and is probably current. Part 21 (2013) is not marked repealed.",
  },
  {
    topic: "Internal MDRS manuals",
    text: "Case review manuals, review instruments and the Policy & Procedures Manual are not public. The prototype uses one synthetic manual.",
  },
];

/** A made-up board of procedures for sample mode: generic names, not MDRS's list. */
export const SAMPLE_PROCEDURES: { name: string; procedures: { procedure_id: string; name: string; request: string; described_in: "division draft" | "director's outline" }[] }[] = [
  {
    name: "Case reviews",
    procedures: [
      { procedure_id: "case-review", name: "Routine case review", request: "Draft a procedure for routine vocational rehabilitation case reviews", described_in: "division draft" },
      { procedure_id: "closed-case-calls", name: "Calls to people whose cases have closed", request: "Draft a procedure for consumer satisfaction calls to people whose VR cases have closed", described_in: "division draft" },
      { procedure_id: "case-file-audit", name: "Case file completeness check", request: "Draft a procedure for checking that case files hold every required form", described_in: "division draft" },
      { procedure_id: "service-timeliness", name: "Timeliness of services", request: "Draft a procedure for reviewing whether services start on time after a plan is signed", described_in: "division draft" },
    ],
  },
  {
    name: "Financial reviews",
    procedures: [
      { procedure_id: "vendor-payments", name: "Vendor payment review", request: "Draft a procedure for reviewing payments to vendors", described_in: "division draft" },
      { procedure_id: "travel-claims", name: "Travel claim review", request: "Draft a procedure for reviewing travel reimbursement claims", described_in: "division draft" },
      { procedure_id: "grant-spending", name: "Grant spending review", request: "Draft a procedure for reviewing how grant funds were spent", described_in: "division draft" },
    ],
  },
  {
    name: "Decision quality",
    procedures: [
      { procedure_id: "eligibility-qa", name: "Quality checks of eligibility decisions", request: "Draft a procedure for quality assurance reviews of disability determination decisions", described_in: "division draft" },
      { procedure_id: "complaints", name: "Complaint handling review", request: "Draft a procedure for reviewing how complaints from the public are handled", described_in: "division draft" },
      { procedure_id: "corrective-actions", name: "Corrective action follow-up", request: "Draft a procedure for following up on corrective action plans", described_in: "division draft" },
    ],
  },
  {
    name: "Monitoring",
    procedures: [
      { procedure_id: "contract-visits", name: "Contract monitoring visit", request: "Draft a procedure for monitoring visits to contracted service providers", described_in: "division draft" },
      { procedure_id: "subrecipients", name: "Subrecipient monitoring", request: "Draft a procedure for monitoring subrecipients of federal funds", described_in: "division draft" },
      { procedure_id: "purchase-cards", name: "Purchase card review", request: "Draft a procedure for reviewing purchase card spending", described_in: "division draft" },
    ],
  },
  {
    name: "Office-wide",
    procedures: [
      { procedure_id: "risk-assessment", name: "Annual risk assessment", request: "Draft a procedure for the annual internal audit risk assessment", described_in: "director's outline" },
      { procedure_id: "data-access", name: "Review of access to case data", request: "Draft a procedure for reviewing who can see case records", described_in: "director's outline" },
      { procedure_id: "property-inventory", name: "Equipment inventory check", request: "Draft a procedure for checking the inventory of equipment bought for consumers", described_in: "director's outline" },
      { procedure_id: "records-retention", name: "Records retention check", request: "Draft a procedure for checking that records are kept and destroyed on schedule", described_in: "director's outline" },
    ],
  },
];

interface SampleRun {
  run_id: string;
  /** The board's procedure this run drafts. */
  procedure_id?: string | null;
  request: string;
  model: string;
  started: number;
  kind: "seed-ready" | "seed-failed" | "new";
  draft: Draft | null;
  finalized: string | null;
  /** How fast this run goes; 1 is about 90 seconds. */
  speed?: number;
  /** An edge case to watch: ?case=slow, switch, fail, credit, credit-reading, many, lost, clean or old on the page
   * address when the run starts. */
  variant?: Variant | null;
  /** The mode it was made in (older drafts keep an older id) and the model each role used; none before modes. */
  mode?: string | null;
  setup?: Setup | null;
  /** Made on the newer models. */
  outside?: boolean;
  /** The models used, as the server names them; older drafts have none. */
  names?: string[] | null;
  /** Archived by staff, and when (ms): left out of the board and the lists, never deleted. */
  archived?: boolean;
  archivedAt?: number;
}

interface SampleState {
  runs: SampleRun[];
  learned: Lesson[];
  removed: string[];
  counter: number;
  /** The models setting: whether this sample account offers a choice, and whether the newer models are on. */
  settings?: { allowed: boolean; on: boolean };
}

/** The choice is offered and the newer models are on, unless the page address says otherwise: `?case=aws` starts
 * on the AWS models, `?case=closed` offers no choice (AWS models only), and `?case=refuse` starts on the AWS models
 * with the server refusing to turn the newer ones on. */
function sampleSettings(): { allowed: boolean; on: boolean } {
  const name = caseName();
  return { allowed: name !== "closed", on: name !== "closed" && name !== "aws" && name !== "refuse" };
}

function caseName(): string | null {
  return typeof window !== "undefined" ? new URLSearchParams(window.location.search).get("case") : null;
}

const clone = <T>(value: T): T => JSON.parse(JSON.stringify(value));
const iso = (ms: number) => new Date(ms).toISOString().replace(/\.\d{3}Z$/, "+00:00");

/** The annual risk assessment, drafted three times: an early test draft (archived), a version finalized on Nov 20,
 * and a newer draft started on Nov 24 that is not finalized yet. Made-up drafts with the sample draft's sections. */
const RISK_TITLE = "Annual Internal Audit Risk Assessment";
export const SAMPLE_HISTORY = { finalized: "sample-risk-finalized", newer: "sample-risk-redraft", archived: "sample-risk-test", own: "sample-own-test" };

function retitled(runId: string, title: string, finalized = false): Draft {
  const draft = clone(FIXTURE_DRAFT);
  draft.run_id = runId;
  draft.title = title;
  if (finalized) {
    draft.flags = draft.flags.map((f) => ({ ...f, resolved: true }));
    draft.state = "finalized";
  }
  return draft;
}

function historySeeds(): SampleRun[] {
  const at = (day: number, hour: number) => Date.UTC(2026, 10, day, hour, 0);
  const risk = SAMPLE_PROCEDURES.flatMap((d) => d.procedures).find((p) => p.procedure_id === "risk-assessment")!;
  const run = (run_id: string, started: number, mode: ModeId, extra: Partial<SampleRun>): SampleRun => ({
    run_id,
    request: risk.request,
    model: SETUPS.newer[mode].writer,
    started,
    kind: "seed-ready",
    draft: retitled(run_id, RISK_TITLE),
    finalized: null,
    procedure_id: risk.procedure_id,
    mode,
    setup: SETUPS.newer[mode],
    outside: true,
    names: namesOf(SETUPS.newer[mode]),
    ...extra,
  });
  return [
    run(SAMPLE_HISTORY.finalized, at(18, 15), "expert", { draft: retitled(SAMPLE_HISTORY.finalized, RISK_TITLE, true), finalized: iso(at(20, 16)) }),
    run(SAMPLE_HISTORY.newer, at(24, 15), "professional", {}),
    run(SAMPLE_HISTORY.archived, at(17, 10), "professional", { archived: true, archivedAt: at(17, 11) }),
    {
      ...run(SAMPLE_HISTORY.own, at(16, 10), "professional", { archived: true, archivedAt: at(16, 12) }),
      request: "Draft a short test procedure to see how drafting works",
      procedure_id: null,
      draft: retitled(SAMPLE_HISTORY.own, "Test Procedure"),
    },
  ];
}

function seed(): SampleState {
  return {
    runs: [
      ...historySeeds(),
      {
        run_id: SEED_RUN,
        request: ready.request,
        model: ready.model as string,
        started: Date.parse(ready.started),
        kind: "seed-ready",
        draft: clone(FIXTURE_DRAFT),
        finalized: null,
        procedure_id: "case-review",
        // Made before the two modes, in what was called Quality: it reads as Expert, and names its models from
        // their labels.
        mode: "quality",
        setup: SETUPS.aws.expert,
      },
      {
        run_id: SEED_FAILED,
        request: failed.request,
        model: failed.model as string,
        started: Date.parse(failed.started) - 86_400_000,
        kind: "seed-failed",
        draft: null,
        finalized: null,
      },
    ],
    learned: [],
    removed: [],
    counter: 0,
    settings: sampleSettings(),
  };
}

function load(): SampleState {
  const saved = localStorage.getItem(STORE);
  return saved ? (JSON.parse(saved) as SampleState) : seed();
}

function save(state: SampleState): void {
  localStorage.setItem(STORE, JSON.stringify(state));
}

function activeLessons(state: SampleState): Lesson[] {
  return [SAMPLE_LESSON, ...state.learned].filter((l) => !state.removed.includes(l.lesson_id));
}

/** The draft a new run produces: the sample draft, with the made-up lesson applied if it is still in use. */
function draftForNewRun(state: SampleState, run: SampleRun): Draft {
  const draft = clone(FIXTURE_DRAFT);
  draft.run_id = run.run_id;
  draft.model = run.model;
  draft.models = run.setup ? Array.from(new Set([run.setup.lead, run.setup.researcher, run.setup.writer])) : [run.model];
  if (run.mode) draft.mode = run.mode;
  if (run.names) draft.model_names = run.names;
  if (run.variant === "switch") {
    // Begun on Opus 4.6, finished by Sonnet 4.6 at Opus's daily limit (see simulator.ts).
    draft.model = "us.anthropic.claude-sonnet-4-6";
    draft.models = ["us.anthropic.claude-opus-4-6-v1", "us.anthropic.claude-sonnet-4-6"];
  }
  const lesson = activeLessons(state).find((l) => l.lesson_id === SAMPLE_LESSON.lesson_id);
  if (lesson) {
    for (const section of draft.sections) {
      for (const block of section.blocks) {
        if (block.block_id === lesson.block_id) {
          block.text = lesson.after;
          block.basis = "practice_lesson";
          block.citations = [];
        }
      }
    }
    draft.lessons_applied = [lesson.lesson_id];
  }
  return draft;
}

/** The draft as the agent wrote it, before staff changed it: what edits are checked against and a replay plays. */
function originalOf(state: SampleState, run: SampleRun): Draft {
  if (run.kind !== "seed-ready") return draftForNewRun({ ...state, learned: [] }, run);
  return run.run_id === SEED_RUN ? clone(FIXTURE_DRAFT) : retitled(run.run_id, run.draft?.title ?? FIXTURE_DRAFT.title);
}

/** `?legacy=1` on the page address opens the finished sample draft as a run saved before the live
 * contract: no reading progress, no activity, no sections in order. For checking the page copes. */
function legacy(): boolean {
  return typeof window !== "undefined" && new URLSearchParams(window.location.search).get("legacy") === "1";
}

const VARIANTS: Variant[] = ["slow", "switch", "fail", "credit", "credit-reading", "many", "lost", "clean", "old"];

function runVariant(): SampleRun["variant"] {
  const name = typeof window !== "undefined" ? new URLSearchParams(window.location.search).get("case") : null;
  return VARIANTS.find((v) => v === name) ?? null;
}

/** The edge case a run is drawn with: its own; the finished sample draft is drawn as an older run with ?case=old. */
function drawnAs(run: SampleRun): Variant | null {
  if (run.variant) return run.variant;
  return run.kind === "seed-ready" && caseName() === "old" ? "old" : null;
}

/** The cases that change a finished run's timeline too. */
const KEPT_IN_TIMELINE: Variant[] = ["many", "lost", "clean", "old"];

/** `?case=long` opens the finished sample draft with a very long title, a step with 27 citations and 150
 * in all; `?case=clear` opens it with every item decided. For checking the page in its extremes. */
function sampleCase(draft: Draft | null): Draft | null {
  const name = typeof window !== "undefined" ? new URLSearchParams(window.location.search).get("case") : null;
  if (!draft || !name) return draft;
  const d = clone(draft);
  if (name === "clear") {
    d.flags = d.flags.map((f) => ({ ...f, resolved: true, resolution_note: f.type === "citation_not_verified" ? "Checked the source by hand." : null }));
  }
  if (name === "long") {
    d.title =
      "Routine Case Review of OVR and OVRB Cases, Including Eligibility, Service, Employment and Closure Files Across Every District and the Office for the Blind";
    const pool = d.sections.flatMap((s) => s.blocks).flatMap((b) => b.citations).filter((c) => c.check === "verified");
    const crowded = d.sections[2].blocks.find((b) => b.block_id === "3.b4")!;
    for (let i = 0; crowded.citations.length < 27; i++) crowded.citations.push(clone(pool[i % pool.length]));
    const bullets = d.sections[3].blocks;
    let total = d.sections.flatMap((s) => s.blocks).reduce((n, b) => n + b.citations.length, 0);
    for (let i = 0; total < 150; i++, total++) {
      const block = bullets[i % bullets.length];
      block.citations.push(clone(pool[i % pool.length]));
      block.basis = "cited";
    }
  }
  return d;
}

/** The run's status now, and its draft: the sections ready so far while it writes, all of it once ready. */
function viewOf(state: SampleState, run: SampleRun): { status: RunStatus; draft: Draft | null } {
  let status: RunStatus;
  let draft: Draft | null;
  if (run.kind === "seed-failed") {
    status = clone(failed as RunStatus);
    status.updated = iso(Date.parse(failed.updated) - 86_400_000);
    // Made before the two modes, in what was called Balanced: it reads as Professional.
    status.mode = "balanced";
    draft = null;
  } else if (run.kind === "seed-ready" && legacy()) {
    status = clone(ready as RunStatus);
    draft = sampleCase(run.draft);
  } else {
    const final = run.draft ?? draftForNewRun(state, run);
    const sim = simulate({
      runId: run.run_id,
      request: run.request,
      model: run.model,
      started: run.started,
      speed: run.speed ?? 1,
      now: run.kind === "seed-ready" ? Number.MAX_SAFE_INTEGER : Date.now(),
      draft: final,
      sectionOf: sectionByRef,
      variant: drawnAs(run),
      ...runShape(run),
    });
    status = sim.status;
    draft = sim.draft;
    if (status.state === "ready" && !run.draft) {
      run.draft = final;
      save(state);
    }
    if (status.state === "ready") draft = run.kind === "seed-ready" && !run.finalized ? sampleCase(run.draft) : run.draft;
  }
  status.run_id = run.run_id;
  status.request = run.request;
  status.started = iso(run.started);
  if (status.state !== "queued") status.model = status.model ?? run.model;
  if (run.finalized) {
    status.state = "finalized";
    status.updated = run.finalized;
  }
  return { status, draft };
}

/** What the simulator needs to know of how a run is made: its mode, setup, the models' names and its cost. */
function runShape(run: SampleRun) {
  if (!run.mode) return {};
  const cost = RUN_COST[run.outside ? "newer" : "aws"][currentModeId(run.mode) as ModeId] ?? null;
  return { mode: run.mode, setup: run.setup ?? null, modelNames: run.names ?? null, cost };
}

function statusOf(state: SampleState, run: SampleRun): RunStatus {
  return viewOf(state, run).status;
}

export function sectionByRef(ref: string): Section | undefined {
  return Object.values(sectionFiles).find((s) => `${s.source_id}#${s.section_id}` === ref);
}

function library(): Library {
  const bySource = new Map<string, Section[]>();
  for (const section of Object.values(sectionFiles)) {
    const list = bySource.get(section.source_id) ?? [];
    list.push(section);
    bySource.set(section.source_id, list);
  }
  const sources: LibrarySource[] = [];
  for (const [sourceId, sections] of bySource) {
    const first = sections[0];
    const headings = Array.from(new Set(sections.map((s) => s.heading)));
    const covers =
      headings.length > 3 ? `${headings.slice(0, 3).join("; ")}; and ${headings.length - 3} more` : headings.join("; ");
    sources.push({
      source_id: sourceId,
      title: SOURCE_TITLES[sourceId] ?? first.citation,
      url: first.url,
      retrieved: first.retrieved,
      status: first.status,
      status_note: first.status_note,
      kind: first.kind,
      jurisdiction: first.jurisdiction,
      official: first.status !== "synthetic",
      covers,
      section_count: CATALOGUE[sourceId]?.sections.length ?? sections.length,
    });
  }
  sources.sort((a, b) => a.title.localeCompare(b.title));
  return { sources, gaps: GAPS };
}

/** Section ids in their own order, as the server sorts them: runs of digits as numbers, the rest as text. */
export function naturalOrder(a: string, b: string): number {
  const split = (x: string) => x.toLowerCase().match(/\d+|\D+/g) ?? [];
  const pa = split(a);
  const pb = split(b);
  for (let i = 0; i < Math.min(pa.length, pb.length); i++) {
    const na = /^\d/.test(pa[i]);
    const nb = /^\d/.test(pb[i]);
    if (na && nb && Number(pa[i]) !== Number(pb[i])) return Number(pa[i]) - Number(pb[i]);
    if (na !== nb) return na ? -1 : 1;
    if (!na && pa[i] !== pb[i]) return pa[i] < pb[i] ? -1 : 1;
  }
  return pa.length - pb.length || (a < b ? -1 : a > b ? 1 : 0);
}

/** A section's short citation within its source, as the server makes it: the citation without the words every
 * section of the source shares (cut back to a comma, else a space); the whole citation when nothing is left. */
export function shortLabels(citations: string[]): string[] {
  if (citations.length === 0) return [];
  let prefix = citations[0];
  for (const c of citations) {
    let i = 0;
    while (i < prefix.length && i < c.length && prefix[i] === c[i]) i++;
    prefix = prefix.slice(0, i);
  }
  const comma = prefix.lastIndexOf(", ");
  const cut = comma >= 0 ? comma + 2 : prefix.lastIndexOf(" ") + 1;
  return citations.map((c) => c.slice(cut).trim().replace(/^,\s*|,\s*$/g, "") || c);
}

/** GET /library/{source_id} in sample mode: the sample catalogue's sections, with the stored heading where the
 * sample keeps the section's words; a source of the live-shaped library is numbered sections without headings. */
async function librarySource(sourceId: string): Promise<LibrarySourceSections | null> {
  const stored = Object.values(sectionFiles).filter((x) => x.source_id === sourceId);
  const ids = CATALOGUE[sourceId]?.sections ?? stored.map((x) => x.section_id);
  if (ids.length) {
    const byId = new Map(stored.map((x) => [x.section_id, x]));
    const ordered = [...ids].sort(naturalOrder);
    const labels = stored.length === ordered.length ? shortLabels(ordered.map((id) => byId.get(id)!.citation)) : ordered;
    return { source_id: sourceId, sections: ordered.map((id, i) => ({ section_id: id, label: labels[i], heading: byId.get(id)?.heading ?? "" })) };
  }
  if (caseName() !== "library") return null;
  const source = (await liveLibrary()).sources.find((x) => x.source_id === sourceId);
  if (!source) return null;
  return { source_id: sourceId, sections: Array.from({ length: source.section_count }, (_, i) => ({ section_id: `s${i + 1}`, label: String(i + 1), heading: "" })) };
}

/** `?case=library`: a library shaped like the live one (237 sources, 6,484 sections), to see the Library page at its
 * real size. Titles and counts as the route gives them; no section text. */
const liveLibrary = () => import("../test/fixtures/library-live.json").then((m) => m.default as Library);

function lessons(state: SampleState): LessonView[] {
  const names = new Map(SAMPLE_PROCEDURES.flatMap((d) => d.procedures.map((p) => [p.procedure_id, p.name] as const)));
  return activeLessons(state).map((lesson) => {
    // A lesson learned here keeps the board procedure of the draft it came from, as the server's does.
    const procedureId = lesson.procedure_id ?? state.runs.find((r) => r.run_id === lesson.run_id)?.procedure_id ?? null;
    return {
      ...lesson,
      procedure_id: procedureId,
      procedure_name: procedureId ? (names.get(procedureId) ?? null) : null,
      cited: lesson.cited ?? [],
      doubt: lesson.doubt ?? null,
      replaces: lesson.replaces ?? [],
      replaced_by: null,
      used_by: state.runs
        .filter((r) => r.draft?.lessons_applied.includes(lesson.lesson_id))
        .map((r) => ({ run_id: r.run_id, title: r.draft!.title })),
    };
  });
}

function summary(state: SampleState, run: SampleRun): RunSummary {
  const status = statusOf(state, run);
  const finished = status.state === "ready" || status.state === "finalized";
  return {
    run_id: run.run_id,
    request: run.request,
    title: finished && run.draft ? run.draft.title : null,
    state: status.state,
    open_flags: finished && run.draft ? openFlags(run.draft).length : 0,
    model: run.model,
    mode: status.mode ?? null,
    procedure_id: run.procedure_id ?? null,
    archived: isArchived(run),
    started: status.started,
    updated: status.updated,
  };
}

/** Archived, unless it was finalized after: finalizing a draft is staff choosing it, as the server counts it. */
function isArchived(run: SampleRun): boolean {
  return Boolean(run.archived) && !(run.finalized && Date.parse(run.finalized) > (run.archivedAt ?? 0));
}

type Row = RunSummary & { updated: string };

/** The server's rule (api/procedure_routes.py `choose`): the current version is the draft finalized most recently,
 * not archived; a newer draft is the newest started after it, neither finalized, failed nor archived; with no
 * current version the row shows the newest draft that did not fail, else the newest. */
export function chooseRuns(rows: Row[]): { current: Row | null; draft: Row | null; shown: Row | null } {
  const live = rows.filter((r) => !r.archived).sort((a, b) => b.started.localeCompare(a.started));
  const current = live.filter((r) => r.state === "finalized").sort((a, b) => b.updated.localeCompare(a.updated) || b.started.localeCompare(a.started))[0] ?? null;
  if (current) {
    const draft = live.find((r) => r.started > current.started && r.state !== "finalized" && r.state !== "failed") ?? null;
    return { current, draft, shown: current };
  }
  return { current: null, draft: null, shown: live.find((r) => r.state !== "failed") ?? live[0] ?? null };
}

function version(row: Row | null) {
  if (!row) return null;
  return { run_id: row.run_id, state: row.state, title: row.title, open_flags: row.open_flags, updated: row.updated, finalized: row.state === "finalized" ? row.updated.slice(0, 10) : null };
}

const sampleProcedure = (id: string) => SAMPLE_PROCEDURES.flatMap((d) => d.procedures).find((p) => p.procedure_id === id);

function json(status: number, body: unknown): Response {
  return new Response(body === undefined ? "" : JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

const notFound = () => json(404, { message: "This draft was not found. It may have been removed." });

const STOP_WORDS = new Set(["that", "this", "with", "from", "each", "every", "when", "they", "their", "them", "have", "will", "shall", "must", "were", "been", "into", "than", "such", "other", "after", "before", "under", "within", "about", "which", "where", "while", "these", "those", "there", "staff", "program", "procedure"]);
const keywords = (text: string) => Array.from(new Set((text.toLowerCase().replace(/\[[^\]]*\]/g, " ").match(/[a-z]{4,}/g) ?? []).filter((w) => !STOP_WORDS.has(w))));

/** Sample mode's "look for a source": stored sample sections that share the most words with the part, each
 * with the sentence that shares most, quoted exactly as stored. None when nothing shares enough. */
export function suggestSources(text: string, cited: string[]): AssistAnswer {
  const wanted = keywords(text);
  const sections = Object.values(sectionFiles);
  const scored = sections
    .map((section) => {
      const ref = `${section.source_id}#${section.section_id}`;
      const sentences = section.text.split(/(?<=[.?!;])\s+|\n+/).map((x) => x.trim()).filter((x) => x.length >= 30);
      let best = { sentence: "", hits: [] as string[] };
      for (const sentence of sentences) {
        const words = new Set(sentence.toLowerCase().match(/[a-z]{4,}/g) ?? []);
        const hits = wanted.filter((w) => words.has(w));
        if (hits.length > best.hits.length) best = { sentence, hits };
      }
      return { section, ref, ...best };
    })
    .filter((x) => x.hits.length >= 3 && !cited.includes(x.ref))
    .sort((a, b) => b.hits.length - a.hits.length)
    .slice(0, 3);
  const quote = (sentence: string) => (sentence.length <= 200 ? sentence : sentence.slice(0, 201).replace(/\s+\S*$/, ""));
  return {
    suggestions: scored.map(({ section, ref, sentence, hits }) => ({
      citation: { section_ref: ref, quote: quote(sentence), label: `${section.citation} (${section.heading})`, check: "verified", reason: null },
      heading: section.heading,
      status: section.status,
      why: `It speaks of ${hits.slice(0, 3).map((w) => `“${w}”`).join(", ")}, as this step does.`,
    })),
    sections_read: sections.length,
    model: "us.anthropic.claude-sonnet-4-6",
    notice: scored.length ? null : "No stored source supports this step. It stays marked for staff.",
  };
}

/** Answers a request the way the backend would. */
/** `?latency=300` on the page address: each answer waits that long, as the real API's round trip does, so the
 * page's loading can be watched and tested in sample mode. None by default. */
export function sampleLatency(): number {
  const asked = typeof window !== "undefined" ? Number(new URLSearchParams(window.location.search).get("latency")) : 0;
  return Number.isFinite(asked) && asked > 0 ? Math.min(asked, 5000) : 0;
}

export async function sampleFetch(url: string, init: RequestInit): Promise<Response> {
  const wait = sampleLatency();
  if (wait) await new Promise((done) => setTimeout(done, wait));
  return answer(url, init);
}

async function answer(url: string, init: RequestInit): Promise<Response> {
  if (localStorage.getItem(OFFLINE) === "1") throw new TypeError("Failed to fetch");
  const headers = (init.headers ?? {}) as Record<string, string>;
  if (headers["x-access-key"] !== SAMPLE_KEY) return json(401, { message: "That key was not accepted." });

  const method = (init.method ?? "GET").toUpperCase();
  const [path, query = ""] = url.replace(/^https?:\/\/[^/]+/, "").split("?");
  const part = new URLSearchParams(query).get("part");
  const parts = path.split("/").filter(Boolean).map(decodeURIComponent);
  const body = init.body ? JSON.parse(String(init.body)) : null;
  const state = load();
  const find = (id: string) => state.runs.find((r) => r.run_id === id);
  // Documents staff add, kept in this tab (api/sampleAdded).
  const added = sampleAdded(method, parts, body, async () => (caseName() === "library" ? (await liveLibrary()).sources : library().sources));
  if (added) return added;

  const settings = state.settings ?? sampleSettings();
  const newerOn = settings.allowed && settings.on;
  if (method === "GET" && path === "/start") {
    // Each part as its own route answers it, in one answer.
    const part = async (route: string) => {
      const reply = await answer(route, init);
      return reply.ok ? reply.json() : null;
    };
    const [modes, settingsNow, models, procedures, runs] = await Promise.all(["/modes", "/settings", "/models", "/procedures", "/runs"].map(part));
    return json(200, { modes, settings: settingsNow, models, procedures, runs });
  }
  if (method === "GET" && path === "/models") return json(200, newerOn ? [...NEWER_MODELS, ...SAMPLE_MODELS] : SAMPLE_MODELS);
  if (method === "GET" && path === "/modes") {
    return json(200, {
      modes: sampleModes(newerOn),
      outside: {
        allowed: settings.allowed,
        on: newerOn,
        provider: "OpenRouter",
        note: "The request and the sections a draft reads are sent to OpenRouter, MDRS documents included.",
      },
    });
  }
  if (path === "/settings" && method === "GET") return json(200, { outside_models: { allowed: settings.allowed, on: newerOn } });
  if (path === "/settings" && method === "PUT") {
    const on = Boolean(body?.outside_models);
    if (!settings.allowed) return json(409, { message: "This account has no choice of models." });
    if (on && caseName() === "refuse") {
      return json(409, { message: "The newer models cannot be used right now: the key for them was not accepted. Ask whoever looks after TraceBright to check it." });
    }
    state.settings = { allowed: settings.allowed, on };
    save(state);
    return json(200, { outside_models: state.settings });
  }

  if (parts[0] === "runs") {
    if (parts.length === 1 && method === "GET") {
      const all = new URLSearchParams(query).get("archived") === "1";
      const rows = [...state.runs].sort((a, b) => b.started - a.started).map((r) => summary(state, r));
      return json(200, all ? rows : rows.filter((r) => !r.archived));
    }
    if (parts.length === 1 && method === "POST") {
      const request = String(body?.request ?? "").trim();
      if (!request) return json(400, { message: "Type what procedure you need first." });
      const modes = sampleModes(newerOn);
      const modeId: string = typeof body?.mode === "string" ? body.mode : modes.find((m) => m.default)!.id;
      const mode = modes.find((m) => m.id === modeId);
      if (!mode) return json(400, { message: "That mode is not offered right now. Pick one of the modes offered." });
      const picked = typeof body?.model === "string" ? body.model : null;
      if (picked && !SAMPLE_MODELS.some((m) => m.model_id === picked)) {
        return json(400, { message: "That model is not answering on this account right now. Pick another model." });
      }
      // A model picked by hand writes every part; otherwise the mode's setup does.
      const made = picked ? { lead: picked, researcher: picked, writer: picked } : mode.setup;
      const model = made.writer;
      const variant = runVariant();
      state.counter += 1;
      const run: SampleRun = {
        run_id: `sample-run-${state.counter}`,
        request,
        model,
        started: Date.now(),
        kind: "new",
        draft: null,
        finalized: null,
        speed: sampleSpeed(),
        procedure_id: typeof body?.procedure_id === "string" ? body.procedure_id : null,
        // The credit can run out only on the newer models.
        variant: variant?.startsWith("credit") && !newerOn ? null : variant,
        mode: mode.id,
        setup: made,
        outside: newerOn && [made.lead, made.researcher, made.writer].some((m) => NEWER_MODELS.some((o) => o.model_id === m)),
        // A run that switched model at a daily limit names its models from their labels.
        names: variant === "switch" ? null : namesOf(made),
      };
      state.runs.push(run);
      save(state);
      return json(200, { run_id: run.run_id });
    }
    const run = find(parts[1]);
    if (!run) return notFound();
    if (parts[2] === "archive" && method === "PUT") {
      const wanted = body?.archived;
      if (typeof wanted !== "boolean") return json(400, { message: "Say whether to archive the draft: archived is true or false." });
      if (wanted !== isArchived(run) && wanted) {
        const now = summary(state, run);
        if (now.state !== "ready" && now.state !== "finalized" && now.state !== "failed") {
          return json(409, { message: "This draft is still being written. It can be archived once it has finished or stopped." });
        }
        const mine = state.runs.filter((r) => r.procedure_id && r.procedure_id === run.procedure_id).map((r) => summary(state, r));
        if (now.state === "finalized" && chooseRuns(mine).current?.run_id === run.run_id && body?.withdraw_current !== true) {
          const name = sampleProcedure(run.procedure_id!)?.name ?? "this procedure";
          return json(409, { message: `This is the current version of ${name}, so it stays on the board. Once a newer draft is finalized, this one can be archived.` });
        }
      }
      if (wanted !== isArchived(run)) {
        run.archived = wanted;
        run.archivedAt = Date.now();
        save(state);
      }
      return json(200, { run_id: run.run_id, archived: wanted });
    }
    if (parts.length === 2 && method === "GET") {
      const view = viewOf(state, run);
      return json(200, part === "status" ? { status: view.status, draft: null } : view);
    }
    if (parts[2] === "assist" && method === "POST") {
      const block = run.draft?.sections.flatMap((x) => x.blocks).find((b) => b.block_id === body?.block_id);
      if (!block) return json(400, { message: "That part is not in this draft." });
      await new Promise((done) => setTimeout(done, 12_000 / sampleSpeed()));
      return json(200, suggestSources(block.text, block.citations.map((c) => c.section_ref)));
    }
    if (parts[2] === "timeline" && method === "GET") {
      const view = viewOf(state, run);
      if (run.kind === "seed-failed" || (run.kind === "seed-ready" && legacy()) || !(view.status.state === "ready" || view.status.state === "finalized")) {
        return json(404, { message: "This run has no timeline, so it cannot be played back. Runs made before this was recorded have none." });
      }
      const written = originalOf(state, run);
      const variant = drawnAs(run);
      return json(
        200,
        timeline({
          runId: run.run_id,
          request: run.request,
          model: run.model,
          started: run.started,
          speed: run.speed ?? 1,
          draft: written,
          sectionOf: sectionByRef,
          variant: variant && KEPT_IN_TIMELINE.includes(variant) ? variant : null,
          ...runShape(run),
        }),
      );
    }
    if (parts[2] === "draft" && method === "PUT") {
      if (run.finalized) return json(409, { message: "This procedure is finalized and can no longer be changed." });
      const original = originalOf(state, run);
      run.draft = recheckEdits(original, body as Draft, sectionByRef);
      save(state);
      return json(200, { saved: iso(Date.now()), draft: run.draft });
    }
    if (parts[2] === "finalize" && method === "POST") {
      if (run.finalized) return json(409, { message: "This procedure is already finalized." });
      const original = originalOf(state, run);
      const current = recheckEdits(original, (body as Draft) ?? run.draft!, sectionByRef);
      const today = new Date().toISOString().slice(0, 10);
      const learned: Lesson[] = pendingLessons(original, current).map((p, i) => ({
        lesson_id: `lesson-${run.run_id}-${i + 1}`,
        procedure: current.title,
        block_id: p.block_id,
        before: p.before,
        after: p.after,
        staff_note: null,
        date: today,
        run_id: run.run_id,
      }));
      run.draft = { ...current, state: "finalized" };
      run.finalized = iso(Date.now());
      state.learned.push(...learned);
      save(state);
      return json(200, { draft: run.draft, lessons: learned, finalized: run.finalized });
    }
    if (parts[2] === "word" && method === "GET") {
      if (!run.draft) return json(409, { message: "The draft is not ready yet." });
      const html = wordDocumentHtml(run.draft, run.finalized ? shortDate(run.finalized) : null, sectionByRef);
      const blob = new Blob([html], { type: "application/msword" });
      const url = typeof URL.createObjectURL === "function" ? URL.createObjectURL(blob) : "blob:sample-word";
      return json(200, { url });
    }
  }

  if (parts[0] === "sections" && parts.length === 3 && method === "GET") {
    const section = sectionByRef(`${parts[1]}#${parts[2]}`);
    if (section) return json(200, section);
    const listed = CATALOGUE[parts[1]]?.sections.includes(parts[2]) || (caseName() === "library" && /^s\d+$/.test(parts[2]));
    return json(404, { message: listed ? "Sample mode keeps the words of only some sections, and not this one." : "This section is not in the TraceBright library." });
  }

  if (method === "GET" && path === "/preflight") {
    const runs = state.runs.filter((r) => r.kind === "new").length;
    return json(200, {
      checked: new Date().toISOString(),
      ready: true,
      checks: [
        { name: "Claude Sonnet 4.6", state: "ok", text: "Answering." },
        { name: "Claude Opus 4.6", state: "warning", text: "At its daily limit until midnight UTC. Pick another model for now." },
        { name: "Claude Haiku 4.5", state: "ok", text: "Answering." },
        { name: "The runtime", state: "ok", text: "Reachable." },
        { name: "Search by meaning", state: "ok", text: "Working." },
        { name: "The library", state: "ok", text: "4 sources and 23 sections loaded." },
        { name: "The last run", state: "ok", text: "Ready in 1 min 28 s." },
        { name: "Drafts being written", state: "ok", text: `${state.runs.filter((r) => r.kind === "new" && !r.draft).length} being written now.` },
        ...(settings.allowed
          ? [caseName()?.startsWith("credit") ? { name: "OpenRouter", state: "warning" as const, text: "The credit has run out." } : { name: "OpenRouter", state: "ok" as const, text: "Answering, with credit left." }]
          : []),
      ],
      runs_today: 3 + runs,
      runs_limit: 20,
    });
  }
  const rowsOf = (id: string) => state.runs.filter((r) => r.procedure_id === id).map((r) => summary(state, r));
  if (method === "GET" && path === "/procedures") {
    return json(200, {
      divisions: SAMPLE_PROCEDURES.map((d) => ({
        name: d.name,
        procedures: d.procedures.map((p) => {
          const { current, draft, shown } = chooseRuns(rowsOf(p.procedure_id));
          return { ...p, run: version(shown), current: version(current), draft: version(draft) };
        }),
      })),
    });
  }
  if (method === "GET" && parts[0] === "procedures" && parts[2] === "history" && parts.length === 3) {
    const procedure = sampleProcedure(parts[1]);
    if (!procedure) return json(404, { message: "That procedure is not on the list of MDRS procedures. Reload the page and pick it again." });
    const rows = rowsOf(procedure.procedure_id).sort((a, b) => b.started.localeCompare(a.started));
    const { current } = chooseRuns(rows);
    return json(200, {
      procedure_id: procedure.procedure_id,
      name: procedure.name,
      drafts: rows.map((r) => ({
        run_id: r.run_id,
        title: r.title,
        state: r.state,
        open_flags: r.open_flags,
        mode: r.mode ?? null,
        started: r.started,
        updated: r.updated,
        finalized: r.state === "finalized" ? r.updated.slice(0, 10) : null,
        archived: Boolean(r.archived),
        current: r.run_id === current?.run_id,
      })),
    });
  }
  if (method === "GET" && path === "/library") return json(200, withSampleAdded(caseName() === "library" ? await liveLibrary() : library()));
  if (method === "GET" && parts[0] === "library" && parts.length === 2) {
    const found = await librarySource(parts[1]);
    return found ? json(200, found) : json(404, { message: "This source is not in the TraceBright library." });
  }
  if (method === "GET" && path === "/lessons") return json(200, lessons(state));
  if (parts[0] === "lessons" && parts.length === 2 && method === "DELETE") {
    state.removed.push(parts[1]);
    save(state);
    return json(200, undefined);
  }

  return json(404, { message: "TraceBright does not know that address." });
}

export function resetSamples(): void {
  localStorage.removeItem(STORE);
}
