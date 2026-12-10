// In the report, how the draft was made in one quiet line. It leads back to the finished stage, the run drawn,
// and offers the replay. Beside it, the mode and the models used, in a few words.
import { useId } from "react";
import type { Draft, RunStatus } from "../../api/types";
import { Icon } from "../../components/Icon";
import { duration } from "../../lib/format";
import { moveToRoute } from "../../lib/move";
import { href, type Route } from "../../lib/router";
import { madeLabel } from "../../lib/madeWith";
import { costShort } from "../../lib/modes";
import { deriveModel } from "./mapModel";

const ROLE_WORDS: Record<string, string> = { lead: "the lead", researcher: "researchers", writer: "writers", writers: "writers", researchers: "researchers" };
const number = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);

/** "7¢" or "$1.38", as the modes give their cost; null when the run has no estimate. */
export function costWords(status: RunStatus): string | null {
  return costShort(number(status.usage?.cost_usd));
}

/** One sentence on what the cost is, and how it splits by role when the run says. */
export function costNote(status: RunStatus): string | null {
  const usage = status.usage;
  if (!usage || number(usage.cost_usd) === null) return null;
  // In the order the run works: the lead, the researchers, the writers, then anything else the run names.
  const order = (role: string) => {
    const i = ["lead", "researcher", "researchers", "writer", "writers"].indexOf(role);
    return i < 0 ? 9 : i;
  };
  const roles = Object.entries(usage.by_role ?? {})
    .sort(([a], [b]) => order(a) - order(b))
    .map(([role, row]) => [role, number(row?.cost_usd)] as const)
    .filter((r): r is readonly [string, number] => r[1] !== null && r[1] > 0)
    .map(([role, usd]) => `${ROLE_WORDS[role] ?? role.replace(/_/g, " ")} ${costShort(usd)}`);
  const assist = number(usage.assist_cost_usd);
  return `An estimate from ${usage.cost_basis || "list prices"}, not the bill${roles.length ? `: ${roles.join(", ")}` : ""}.${assist ? ` Help on open items since: ${costShort(assist)}.` : ""}`;
}

/** How long the run took to make the draft, in whole seconds, as it recorded; NaN when it cannot say. */
export function madeSeconds(status: RunStatus): number {
  const activity = status.activity ?? [];
  const searchStage = status.stages?.find((s) => s.name === "search");
  const checkStage = status.stages?.find((s) => s.name === "check");
  const start = searchStage?.started ?? (activity.length ? status.started : null);
  const end = checkStage?.ended ?? (activity.length ? activity[activity.length - 1].time : null);
  const seconds = number(status.usage?.seconds) ?? (start && end ? (Date.parse(end) - Date.parse(start)) / 1000 : NaN);
  return Number.isFinite(seconds) && seconds > 0 ? Math.round(seconds) : NaN;
}

/** "Made in 1 min 25 s for $1.38: 6 searches, 8 researchers, 6 writers, 50 quotes checked", from
 * what the run recorded. */
export function storyLine(status: RunStatus, draft: Draft | null): string | null {
  const activity = status.activity ?? [];
  const seconds = madeSeconds(status);
  const cost = costWords(status);
  const model = deriveModel(status, draft);
  const parts: string[] = [];
  const searches = model.stages.search.detail;
  if (searches) parts.push(searches);
  if (status.researchers.length) parts.push(`${status.researchers.length} researcher${status.researchers.length === 1 ? "" : "s"}`);
  if (status.writers?.length) parts.push(`${status.writers.length} writers`);
  if (status.citations_checked) parts.push(`${status.citations_checked} ${status.citations_checked === 1 ? "quote" : "quotes"} checked`);
  if (!Number.isFinite(seconds) || seconds <= 0) {
    if (cost) return `Made for ${cost}${parts.length ? `: ${parts.join(", ")}` : ""}`;
    return parts.length && activity.length ? `How it was made: ${parts.join(", ")}` : null;
  }
  return `Made in ${duration(seconds)}${cost ? ` for ${cost}` : ""}${parts.length ? `: ${parts.join(", ")}` : ""}`;
}

export function Story({ status, draft, replayHref, runId }: { status: RunStatus; draft: Draft; replayHref: string | null; runId?: string }) {
  const line = storyLine(status, draft);
  const note = costNote(status);
  const noteId = useId();
  const made = madeLabel(draft, status);
  if (!line && !made) return null;
  const stage: Route | null = runId ? { page: "made", runId } : null;
  return (
    <section className="story" aria-label="How it was made">
      <div className="story-row">
        {!line ? null : stage ? (
          <a
            className="story-line"
            href={href(stage)}
            aria-describedby={note ? noteId : undefined}
            onClick={(e) => {
              if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
              e.preventDefault();
              moveToRoute(stage);
            }}
          >
            <Icon name="chevron" />
            <span className="num">
              {line}
              <span className="visually-hidden">. Show the run drawn.</span>
            </span>
          </a>
        ) : (
          <p className="story-line" tabIndex={note ? 0 : undefined} aria-describedby={note ? noteId : undefined}>
            <span className="num">{line}</span>
          </p>
        )}
        {line && note && (
          <p className="story-note" id={noteId} role="tooltip">
            {note}
          </p>
        )}
        {(made || replayHref) && (
          <span className={`story-sub${line ? "" : " is-alone"}`}>
            {made && <span className="story-made num">{made}</span>}
            {replayHref && (
              <a className="link-btn with-icon story-replay" href={replayHref}>
                <Icon name="restart" />
                Replay how it was made
              </a>
            )}
          </span>
        )}
      </div>
    </section>
  );
}
