// Where a draft stands, as a filled tag: a shape and a few words, never pressed. The procedures on the home page,
// a procedure's history and every row of Drafts use it.
import type { RunState } from "../api/types";
import { shortDate } from "../api/messages";
import { Icon } from "../components/Icon";

export type Standing = "none" | "drafting" | "drafted" | "finalized" | "failed" | "current" | "archived";

/** A run's state as it stands for staff: drafting until it is ready, then drafted or finalized, or failed. */
export function standingOf(state: RunState | null | undefined, finalized = false): Standing {
  if (!state) return "none";
  if (finalized || state === "finalized") return "finalized";
  if (state === "ready") return "drafted";
  if (state === "failed") return "failed";
  return "drafting";
}

/** "Drafted · 12 open", "Finalized Nov 27, 2026", "Not started". A newer draft beside a procedure's current version
 * is "Draft in progress" while it is written. */
export function standingWords(s: Standing, open = 0, finalizedOn: string | null = null, newer = false): string {
  switch (s) {
    case "none":
      return "Not started";
    case "drafting":
      return newer ? "Draft in progress" : "Drafting";
    case "failed":
      return "Could not finish";
    case "finalized":
      return finalizedOn ? `Finalized ${shortDate(finalizedOn)}` : "Finalized";
    case "current":
      return "Current version";
    case "archived":
      return "Archived";
    default:
      return open > 0 ? `Drafted · ${open} open` : "Drafted";
  }
}

const GLYPH = { none: "ring", failed: "fail", finalized: "check", current: "check", archived: "archive", drafted: "flag" } as const;

export function DraftTag({ standing, open = 0, finalizedOn = null, newer = false }: { standing: Standing; open?: number; finalizedOn?: string | null; newer?: boolean }) {
  const words = standingWords(standing, open, finalizedOn, newer);
  const tone = standing === "none" || standing === "archived" ? " is-quiet" : standing === "failed" ? " is-stop" : "";
  return (
    <span className={`tag${tone}`}>
      {standing === "drafting" ? <span className="tag-live" aria-hidden="true" /> : <Icon name={GLYPH[standing]} />}
      {words}
    </span>
  );
}
