// Mirrors the Python models in app/core. Keep the field names identical.

// core/sources.py
export type Kind = "law" | "rule" | "guidance" | "standard" | "practice" | "manual" | "template";
export type Jurisdiction = "federal" | "mississippi" | "mdrs" | "professional";
export type SourceStatus = "in_force" | "proposed" | "repealed" | "old_edition" | "synthetic" | "unknown";

export interface SourceRecord {
  source_id: string;
  title: string;
  url: string;
  retrieved: string;
  status: SourceStatus;
  status_note: string;
  kind: Kind;
  jurisdiction: Jurisdiction;
  official: boolean;
}

export interface Section {
  source_id: string;
  section_id: string;
  citation: string;
  heading: string;
  text: string;
  kind: Kind;
  jurisdiction: Jurisdiction;
  status: SourceStatus;
  status_note: string;
  url: string;
  retrieved: string;
  origin: "library" | "web_found";
}

// core/search.py
export interface SearchHit {
  section_ref: string;
  citation: string;
  heading: string;
  snippet: string;
  status: string;
  score: number;
}

// core/draft.py
export type CitationCode =
  | "quote_not_found"
  | "quote_in_other_section"
  | "section_not_found"
  | "quote_too_short"
  | "not_read_this_run"
  | "number_not_in_quote";

export interface Citation {
  section_ref: string;
  quote: string;
  label: string;
  check: "verified" | "not_verified";
  reason: CitationCode | null;
}

export type Basis = "cited" | "practice_lesson" | "none_identified";

export interface Block {
  block_id: string;
  kind: "step" | "paragraph" | "bullet";
  heading: string | null;
  actor: string | null;
  text: string;
  citations: Citation[];
  basis: Basis;
  edited_by_staff: boolean;
  /** practice_lesson only: the lesson the block follows, and the date of the staff edit that taught it. */
  lesson_id?: string | null;
  lesson_date?: string | null;
}

export type FlagType =
  | "missing_reference"
  | "outdated_reference"
  | "conflicting_reference"
  | "open_question"
  | "citation_not_verified"
  | "number_not_in_quote"
  | "thin_coverage";

export interface Flag {
  flag_id: string;
  type: FlagType;
  block_id: string | null;
  text: string;
  raised_by: "writer" | "code";
  resolved: boolean;
  resolution_note: string | null;
}

export interface DraftSection {
  number: number;
  title: string;
  blocks: Block[];
}

export interface Draft {
  run_id: string;
  title: string;
  procedure_kind: "new" | "existing";
  sections: DraftSection[];
  flags: Flag[];
  lessons_applied: string[];
  /** The model that finished the draft. */
  model: string | null;
  /** Every model that wrote a part, in the order they wrote. More than one when a run switched model. */
  models?: string[] | null;
  /** The mode the draft was made in (GET /modes). Older drafts may keep an older id; absent before modes. */
  mode?: string | null;
  /** The models used, as short names in display order ("Sonnet 5.5", "Haiku 5.5"). Absent on older drafts. */
  model_names?: string[] | null;
  state: "draft" | "finalized";
}

export interface Lesson {
  lesson_id: string;
  procedure: string;
  block_id: string;
  before: string;
  after: string;
  staff_note: string | null;
  date: string;
  run_id: string;
  /** The board procedure the edit was made in; null for a typed request and on older lessons. */
  procedure_id?: string | null;
  /** The part as staff find it ("Step 7.3", "Section 7, Sampling process"); absent on older lessons. */
  where?: string | null;
  /** What the edited part cited when staff finalized it. */
  cited?: string[];
  /** Code's warning when the part's quote was not found word for word, or the edit states a number its quoted words do not hold. */
  doubt?: string | null;
  /** The lessons this edit replaces. */
  replaces?: string[];
}

// core/runs.py
export type RunState =
  | "queued"
  | "planning"
  | "researching"
  | "writing"
  | "checking"
  | "ready"
  | "finalized"
  | "failed";

export const FINISHED: RunState[] = ["ready", "finalized", "failed"];

export interface ResearcherStatus {
  angle: string;
  state: "waiting" | "working" | "done" | "failed";
  sections_read: number;
  findings: number;
  note: string | null;
  /** When it started and ended (the run, drawn). */
  started?: string | null;
  ended?: string | null;
  /** Quotes it handed in that code refused. Null on runs saved before it was kept. */
  refused?: number | null;
  /** The sections read for it, in the order read (as many as `sections_read`). Null on older runs. */
  read_refs?: string[] | null;
  /** The sections it has a quote from that code found, in the order first found. Null on older runs. */
  found_refs?: string[] | null;
}

export type StageName = "search" | "plan" | "read" | "write" | "check";

/** One of the five stages of a run, in order. */
export interface Stage {
  name: StageName;
  state: "waiting" | "working" | "done";
  started: string | null;
  ended: string | null;
  /** One plain phrase, for example "12 searches" or "17 researchers". */
  detail: string | null;
}

/** One writer, present from the moment writing is planned. */
export interface WriterStatus {
  name: string;
  /** The section numbers it writes. */
  sections: number[];
  state: "waiting" | "working" | "checking" | "done" | "failed";
  /** How many of its citations code has checked. */
  citations: number;
  started: string | null;
  ended: string | null;
  /** How many times code sent its sections back to be fixed (0 or 1 today). Null on older runs. */
  returned?: number | null;
}

export interface Notice {
  time: string;
  level: "info" | "warning";
  message: string;
}

export interface RunError {
  code: string;
  /** The short reason, as staff read it. */
  message: string;
  saved?: string | null;
  next_step?: string | null;
}

export type ActivityKind = "plan" | "search" | "read" | "finding" | "wrote" | "checked" | "notice";

/** One thing that just happened in a run (the live contract). Every one is true: code writes it when done. */
export interface Activity {
  time: string;
  kind: ActivityKind;
  /** A researcher's angle name, or Lead, Writer, TraceBright. */
  who: string;
  /** One plain sentence, 140 characters or fewer, no ids. */
  text: string;
  section_ref?: string | null;
  source_id?: string | null;
  citation?: string | null;
  /** For a finding: the quoted words, already found word for word by code. */
  quote?: string | null;
}

/** How much of one source a run has read. The page draws it as a strip of its sections. */
export interface SourceProgress {
  source_id: string;
  /** Short name as staff read it, for example "34 CFR Part 361". */
  title: string;
  status: SourceStatus;
  /** Sections the source has in the library. */
  section_count: number;
  /** Positions (0-based, in the source's own order) of the sections read so far. */
  read: number[];
  /** Positions of sections where a quote has been found and checked by code. */
  found: number[];
  /** The section ref of each position in `found`, in the same order, so a lit section opens exactly. Runs
   * without it still draw; a lit cell then opens the source's cited sections. */
  found_refs?: string[];
  /** The section ref of each position in `read`, in the same order. */
  read_refs?: string[];
}

export interface RunStatus {
  run_id: string;
  request: string;
  state: RunState;
  /** The model that finished the run, or is working now. */
  model: string | null;
  /** Every model that has written a part so far, in order. */
  models?: string[] | null;
  /** The mode the draft is made in. */
  mode?: string | null;
  /** The models used, as short names in display order. Absent on older runs. */
  model_names?: string[] | null;
  procedure_kind: "new" | "existing" | null;
  researchers: ResearcherStatus[];
  notices: Notice[];
  error: RunError | null;
  citations_checked: number;
  citations_verified: number;
  started: string;
  updated: string;
  // The live contract. Runs saved before it lack these fields: treat them as absent.
  /** How long a draft usually takes now, in seconds. The wait is worded from this. */
  typical_seconds?: number | null;
  sections_total?: number;
  /** Sections written and checked, in the order they finished. */
  sections_ready?: number[];
  /** What just happened, oldest first, at most the latest 60. */
  activity?: Activity[];
  /** Every source touched so far, in the order first touched. Kept on the final status. */
  sources?: SourceProgress[];
  /** The five stages, in order (the run, drawn). */
  stages?: Stage[];
  /** The writers, from the moment writing is planned. */
  writers?: WriterStatus[];
  /** Set when the run ends: how long it took and what it would cost at list prices. Read defensively. */
  usage?: RunUsage | null;
  // Found, refused, and the last check (the run screen). Null or absent on runs saved before them: the page draws
  // nothing from them then, and never shows them as 0.
  /** Quotes code has found word for word and accepted so far, the writers' own included; only grows. */
  quotes_found?: number | null;
  /** Quotes code has refused so far; only grows. */
  quotes_refused?: number | null;
  /** Every section ref the first searches reached, once each; null until they have run, then fixed. */
  search_hits?: string[] | null;
  /** The last check; null until the check stage starts. */
  review?: Review | null;
}

/** The last check, as it runs and when it ends. Every number is counted when the thing has happened. */
export interface Review {
  /** Parts of the draft the claim check reads; null when the recipe has no claim check. */
  parts: number | null;
  /** Parts whose reader has answered; grows a batch at a time, and can end below `parts`. */
  parts_checked: number;
  editor: "off" | "reading" | "done";
  /** Set together when the check ends; null until then. */
  parts_taken_out?: number | null;
  citations_taken_off?: number | null;
  items_raised?: number | null;
  items_dropped?: number | null;
}

export interface RunUsage {
  seconds?: number | null;
  /** An estimate at list prices, not the bill. Null when a model has no listed price. */
  cost_usd?: number | null;
  cost_basis?: string | null;
  tokens?: { input?: number; output?: number; cache_read?: number; cache_write?: number } | null;
  /** Each role's tokens and cost, and under `models` each model that really answered for it. */
  by_role?: Record<
    string,
    { cost_usd?: number | null; input?: number; output?: number; cache_read?: number; cache_write?: number; models?: Record<string, { cost_usd?: number | null; provider?: "aws" | "openrouter" } | null> | null } | null
  > | null;
  models?: string[] | null;
  /** The mode the draft was made in. */
  mode?: string | null;
  /** The model each role was asked to use. */
  asked?: Record<string, string> | null;
  /** What help on open items has cost since. */
  assist_cost_usd?: number | null;
}

// core/settings.py ModelChoice, plus the default mark GET /models adds.
export interface ModelChoice {
  model_id: string;
  /** The plain model name, shown as given. */
  label: string;
  rank: number;
  default: boolean;
  provider?: "aws" | "openrouter";
}

export type ModeId = "professional" | "expert";
/** Ids drafts made before the two modes may keep: quality reads as Expert, balanced and low_cost as Professional. */
export type OlderModeId = "quality" | "balanced" | "low_cost";

/** GET /modes: one way of making a draft, with the model each role uses in it now. */
export interface RunMode {
  id: ModeId;
  name: string;
  /** Its one use, in a few words ("Everyday use"). */
  line: string;
  default: boolean;
  setup: { lead: string; researcher: string; writer: string };
  /** Rough, from drafts already made; null until measured. */
  about_cost_usd: number | null;
  about_seconds: number | null;
}

/** Whether the deployment offers a choice of models, and whether the newer models are in use (`on`). When
 * `on` is false drafts use the models on the agency's AWS account. */
export interface OutsideModels {
  allowed: boolean;
  on: boolean;
  provider: string;
  /** What is sent outside, in the server's words. */
  note: string;
}

export interface Modes {
  modes: RunMode[];
  outside: OutsideModels;
}

/** GET /settings, PUT /settings {outside_models: boolean}. `on` true means the newer models. */
export interface Settings {
  outside_models: { allowed: boolean; on: boolean };
}

// Shapes of the API answers (backend.md task 5.3) that have no single core model.

export interface StartRunInput {
  request: string;
  notes?: string;
  attachment?: File | null;
  model?: string | null;
  /** The mode to make it in; the server uses its default when none is given. */
  mode?: ModeId | null;
  /** The procedure on the board this run drafts, kept on the run. */
  procedure_id?: string | null;
}

/** GET /procedures: MDRS's procedures by division, each with its current version and a newer draft. */
export interface ProcedureRun {
  run_id: string;
  state: RunState;
  title: string | null;
  open_flags: number;
  updated: string;
  /** The date staff finalized it, or null. */
  finalized: string | null;
}

export interface Procedure {
  procedure_id: string;
  name: string;
  /** The sentence sent when staff start it. */
  request: string;
  described_in: "division draft" | "director's outline";
  /** What the row shows: the current version, else the newest draft that did not fail. */
  run: ProcedureRun | null;
  /** The current version: the draft finalized most recently that is not archived. Absent on an older server. */
  current?: ProcedureRun | null;
  /** A newer draft started after the current version and not yet finalized; null without a current version. */
  draft?: ProcedureRun | null;
}
// ProcedureRun.finalized is a date, YYYY-MM-DD in UTC.

/** GET /procedures/{id}/history: every draft made for a procedure, archived ones included, newest first. */
export interface ProcedureHistory {
  procedure_id: string;
  name: string;
  drafts: HistoryDraft[];
}

export interface HistoryDraft {
  run_id: string;
  title: string | null;
  state: RunState;
  open_flags: number;
  /** The mode it was made in (an older id, or null when it is not known). */
  mode: string | null;
  started: string;
  updated: string;
  /** The date staff finalized it (YYYY-MM-DD, UTC), or null. */
  finalized: string | null;
  archived: boolean;
  /** The procedure's current version. */
  current: boolean;
}

export interface Procedures {
  divisions: { name: string; procedures: Procedure[] }[];
}

/** GET /runs: one row of the Drafts page. Archived drafts come only with `?archived=1`. */
export interface RunSummary {
  run_id: string;
  request: string;
  title: string | null;
  state: RunState;
  open_flags: number;
  model: string | null;
  /** The mode it was made in (an older id, or null when not known); absent on an older server. */
  mode?: string | null;
  /** The procedure on the board it was started for; null for an own request. */
  procedure_id?: string | null;
  archived?: boolean;
  started: string;
  updated: string;
}

/** GET /runs/{id}: the status, and the draft: the sections ready so far while writing, all of it once ready.
 * `?part=status` answers the status alone, cheaply, with `draft: null`. */
export interface RunView {
  status: RunStatus;
  draft: Draft | null;
}

/** GET /library */
export interface LibrarySource extends SourceRecord {
  covers: string;
  section_count: number;
  /** Only on a document staff added: when, and from which file. */
  added?: { on: string; file_name: string } | null;
}

export interface LibraryGap {
  topic: string;
  text: string;
}

export interface Library {
  sources: LibrarySource[];
  gaps: LibraryGap[];
  /** Whether staff may add a document here (absent on an older server: not offered). */
  can_add?: boolean;
}

/** GET /library/{source_id}: a source's sections in their own order, without their text. `label` is the section's
 * short citation or number within the source ("361.45", "Rule 1.00", "¶ 4.01"). */
export interface LibrarySourceSections {
  source_id: string;
  sections: { section_id: string; label: string; heading: string }[];
}

/** GET /lessons: a lesson and the later drafts that used it. */
export interface LessonView extends Lesson {
  used_by: { run_id: string; title: string }[];
  /** The board's name for the procedure; null when the edit came from a typed request. */
  procedure_name?: string | null;
  /** A later staff edit of the same part that replaced this one; it is not used while that one stands. */
  replaced_by?: { lesson_id: string; date: string } | null;
}

/** POST /runs/{id}/finalize */
export interface FinalizeResult {
  draft: Draft;
  lessons: Lesson[];
  finalized: string;
  /** Set when the edits could not be learned from (lessons switched off or not saved). */
  notice?: string;
}

/** GET /preflight: whether everything a demo needs is working. */
export interface PreflightCheck {
  name: string;
  state: "ok" | "warning" | "failed";
  text: string;
}

export interface Preflight {
  ready: boolean;
  checks: PreflightCheck[];
  runs_today: number;
  runs_limit: number;
  /** When these checks were made (ISO); absent on an older server. */
  checked?: string;
}

/** GET /start: each part as its own route answers it, or null when the server could not make it. */
export interface StartAnswer {
  modes: Modes | null;
  settings: Settings | null;
  models: ModelChoice[] | null;
  procedures: Procedures | null;
  runs: RunSummary[] | null;
}

/** GET /runs/{id}/timeline: a finished run as it happened, to play back through the live screen.
 * snapshots[0].status is the whole status (without activity); each later one holds only the top-level
 * fields that changed. The status at snapshot n is snapshots 0 to n merged in order. */
export interface Timeline {
  run_id: string;
  started: string;
  finished: string;
  activity: Activity[];
  snapshots: { t: number; status: Partial<RunStatus> }[];
  /** The draft as the agent wrote it, never staff's later edits. Absent on timelines saved before it was kept. */
  draft?: Draft | null;
}

/** POST /runs/{id}/assist {block_id, kind: "find_source"}: stored sources that could support a part. Each
 * citation's quote has been found word for word by code; the page still waits for the save's check. */
export interface Suggestion {
  citation: Citation;
  heading: string;
  status: SourceStatus;
  /** One plain sentence. */
  why: string;
}

export interface AssistAnswer {
  suggestions: Suggestion[];
  sections_read: number;
  notice: string | null;
  /** The model that looked. */
  model?: string | null;
}
