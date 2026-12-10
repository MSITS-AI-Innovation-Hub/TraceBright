// Plain words for codes the draft carries. Citation messages match core/errors.py exactly.
import type { CitationCode, FlagType, RunState, SourceStatus } from "./types";

const CITATION_MESSAGES: Record<CitationCode, string> = {
  quote_not_found:
    "The quoted words were not found in this section. Check the source before relying on this step.",
  quote_in_other_section: "The quoted words were not found in this section. They appear in another section.",
  section_not_found: "This section is not in the TraceBright library.",
  quote_too_short: "The quoted words are too few to check.",
  not_read_this_run: "This source was cited without being read during this run.",
  number_not_in_quote: 'The step says "a number", but the quoted source text does not.',
};

export function citationMessage(code: string | null): string {
  if (code && code in CITATION_MESSAGES) return CITATION_MESSAGES[code as CitationCode];
  return "This citation could not be checked. Check the source before relying on this step.";
}

/** Flag groups in the order staff should work through them: first what decides whether a step can be relied on. */
export const FLAG_GROUPS: { type: FlagType; title: string; one: string; many: string; hint: string; first: boolean }[] = [
  {
    type: "citation_not_verified",
    title: "Citations that need review",
    one: "citation needs review",
    many: "citations need review",
    hint: "The quoted words were not found where the draft says. Open the citation and check the source before relying on the step.",
    first: true,
  },
  {
    type: "number_not_in_quote",
    title: "Numbers not in the quoted words",
    one: "number not in the quote",
    many: "numbers not in the quote",
    hint: "The step states a number, such as a deadline, that the quoted source text does not contain. Confirm the number.",
    first: true,
  },
  {
    type: "conflicting_reference",
    title: "Conflicting references",
    one: "conflicting reference",
    many: "conflicting references",
    hint: "Two sources say different things. Decide which one applies.",
    first: true,
  },
  {
    type: "outdated_reference",
    title: "Outdated references",
    one: "outdated reference",
    many: "outdated references",
    hint: "A source may be out of date. Confirm the current version before relying on it.",
    first: true,
  },
  {
    type: "missing_reference",
    title: "Missing references",
    one: "missing reference",
    many: "missing references",
    hint: "TraceBright found no source for these. Add one, or keep the step as MDRS practice.",
    first: false,
  },
  {
    type: "open_question",
    title: "Open questions",
    one: "open question",
    many: "open questions",
    hint: "Decisions only MDRS staff can make. Answer them, or note who will.",
    first: false,
  },
  {
    type: "thin_coverage",
    title: "Little found",
    one: "topic with little found",
    many: "topics with little found",
    hint: "The library held little on these topics. The steps that cover them rest on fewer sources.",
    first: false,
  },
];

export function flagTypeName(type: FlagType, count = 1): string {
  const group = FLAG_GROUPS.find((g) => g.type === type);
  if (!group) return count === 1 ? "item" : "items";
  return count === 1 ? group.one : group.many;
}

/** The second small label after a chip. Empty when nothing needs saying. */
export function statusQualifier(status: SourceStatus, origin: string, retrieved: string, note: string): string {
  if (origin === "web_found") return `found on the web, ${shortDate(retrieved)}`;
  switch (status) {
    case "proposed":
      return "proposed, not in force";
    case "repealed":
      return "repealed";
    case "old_edition": {
      const year = note.match(/\b(19|20)\d{2}\b/);
      return year ? `${year[0]} edition` : "older edition";
    }
    case "synthetic":
      return "synthetic";
    case "unknown":
      return "status not confirmed";
    default:
      return "";
  }
}

/** Why a citation carries the dagger, 27† (export/word.py OUTDATED): its source is an older edition, proposed or
 *  repealed, so the current law may say something different. Empty for any other source: its number is plain, and its
 *  status is the tag beside its quote and in its source card. */
export function daggerWords(status: SourceStatus | null | undefined): string {
  switch (status) {
    case "old_edition":
      return "from an older edition";
    case "proposed":
      return "from a proposed text, not in force";
    case "repealed":
      return "from a repealed text";
    default:
      return "";
  }
}

export const STATUS_NAMES: Record<SourceStatus, string> = {
  in_force: "In force",
  proposed: "Proposed, not in force",
  repealed: "Repealed",
  old_edition: "Older edition",
  synthetic: "Synthetic example",
  unknown: "Status not confirmed",
};

export function runStateLabel(state: RunState, openFlags: number): string {
  switch (state) {
    case "ready":
      return openFlags > 0 ? `Ready, ${plural(openFlags, "open item")}` : "Ready";
    case "finalized":
      return "Finalized";
    case "failed":
      return "Could not finish";
    default:
      return "Drafting…";
  }
}

const MODEL_LABELS: Record<string, string> = {
  "us.anthropic.claude-opus-5-5": "Claude Opus 5.5",
  "us.anthropic.claude-sonnet-5-5": "Claude Sonnet 5.5",
  "us.anthropic.claude-opus-4-6-v1": "Claude Opus 4.6",
  "us.anthropic.claude-sonnet-4-6": "Claude Sonnet 4.6",
  "us.anthropic.claude-opus-4-5-20251101-v1:0": "Claude Opus 4.5",
  "us.anthropic.claude-sonnet-4-5-20250929-v1:0": "Claude Sonnet 4.5",
  "us.anthropic.claude-haiku-4-5-20251001-v1:0": "Claude Haiku 4.5",
};

/** Labels as the server gives them (GET /models); its labels win. */
const GIVEN = new Map<string, string>();

export function rememberModelLabels(models: { model_id: string; label: string }[]): void {
  for (const m of models) if (m.label) GIVEN.set(m.model_id, m.label);
}

export function modelLabel(modelId: string | null): string {
  if (!modelId) return "the default model";
  const given = GIVEN.get(modelId) ?? MODEL_LABELS[modelId];
  if (given) return given;
  // An id the page has not been told of, such as "us.anthropic.claude-sonnet-4-5-20250929-v1:0" or
  // "anthropic/claude-opus-5.5": named from the id itself.
  const m = modelId.match(/claude-(opus|sonnet|haiku)-(\d+)(?:[.-](\d))?(?:-\d{8})?(?:-v\d+(?::\d+)?)?$/);
  return m ? `Claude ${m[1][0].toUpperCase()}${m[1].slice(1)} ${m[2]}${m[3] ? `.${m[3]}` : ""}` : modelId;
}

/** Every model that wrote, by name: "Claude Sonnet 4.6", or "Claude Opus 4.6 and Claude Sonnet 4.6" when a run
 * switched. From the list the run keeps; the one model it names when it keeps no list. */
export function modelsLabel(models: (string | null)[] | null | undefined, model: string | null = null): string {
  const ids = [...(models ?? []), ...(model ? [model] : [])].filter((m): m is string => Boolean(m));
  const names = [...new Set(ids.map((m) => modelLabel(m)))];
  if (names.length === 0) return modelLabel(null);
  return names.length === 1 ? names[0] : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}

/** Who wrote a draft: every model in the draft's list, else the run's, else the one model either names. */
export function writtenBy(draft: { model: string | null; models?: string[] | null } | null, status: { model: string | null; models?: string[] | null } | null): string {
  if (draft?.models?.length) return modelsLabel(draft.models, draft.model);
  if (status?.models?.length) return modelsLabel(status.models, draft?.model ?? status.model);
  return modelLabel(draft?.model ?? status?.model ?? null);
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** "2026-11-26" or an ISO time -> "Nov 26, 2026", read as a calendar date. */
export function shortDate(value: string): string {
  const match = value.match(/^(\d{4})-(\d{2})-(\d{2})/);
  if (!match) return value;
  if (value.length > 10) {
    const d = new Date(value);
    return `${MONTHS[d.getMonth()]} ${d.getDate()}, ${d.getFullYear()}`;
  }
  return `${MONTHS[Number(match[2]) - 1]} ${Number(match[3])}, ${match[1]}`;
}

export function clockTime(iso: string): string {
  const d = new Date(iso);
  const h = d.getHours();
  const m = String(d.getMinutes()).padStart(2, "0");
  return `${h % 12 === 0 ? 12 : h % 12}:${m} ${h < 12 ? "am" : "pm"}`;
}

/** "Today", "Yesterday", a weekday within the week, otherwise a date. */
export function dayLabel(iso: string, now = new Date()): string {
  const d = new Date(iso);
  const start = (x: Date) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const days = Math.round((start(now) - start(d)) / 86_400_000);
  if (days === 0) return "Today";
  if (days === 1) return "Yesterday";
  if (days > 1 && days < 7) return ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"][d.getDay()];
  return shortDate(iso);
}

export function plural(n: number, one: string, many = `${one}s`): string {
  return `${n} ${n === 1 ? one : many}`;
}

const LONG_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

/** Writes ISO dates inside a backend message as words: "2026-11-26" -> "November 26, 2026". */
export function friendlyDates(text: string): string {
  return text.replace(/\b(\d{4})-(\d{2})-(\d{2})\b/g, (_, y, m, d) => `${LONG_MONTHS[Number(m) - 1]} ${Number(d)}, ${y}`);
}

/** A flag as staff should read it: dates in words, and without the writer's internal finding numbers ("(finding f-39)"). */
export function flagWords(text: string): string {
  const ids = "f-[\\w-]+(?:(?:,|\\s+and)\\s*f-[\\w-]+)*";
  return friendlyDates(text)
    .replace(new RegExp(`\\s*\\((?:findings?|see)\\s+${ids}\\)`, "gi"), "")
    .replace(new RegExp(`,\\s*findings?\\s+${ids}(?=\\))`, "gi"), "")
    .replace(/\s+([.,;])/g, "$1");
}

/** The researcher's topic in plain words. The follow-up researchers carry a code-made name. */
export function angleWords(angle: string): string {
  const follow = angle.match(/^Sections the sources point to(?:\s*\((\d+)\))?$/);
  if (!follow) return angle;
  return follow[1] ? `Laws and rules the sources refer to (part ${follow[1]})` : "Laws and rules the sources refer to";
}

export function elapsedLabel(fromIso: string, now: number): string {
  const minutes = Math.floor((now - Date.parse(fromIso)) / 60_000);
  if (minutes < 1) return "under a minute so far";
  return `${minutes} min so far`;
}

/** A part staff changed. The server checks its citations again on every save: "re-checked" once its
 * words have been checked and every citation passed; any that failed show their own Needs review chip. */
export function editedWords(checked: boolean, citations: { check: string }[]): string {
  if (!checked) return "Edited by staff · not yet re-checked";
  if (citations.length > 0 && citations.every((c) => c.check === "verified")) return "Edited by staff · re-checked";
  return "Edited by staff";
}
