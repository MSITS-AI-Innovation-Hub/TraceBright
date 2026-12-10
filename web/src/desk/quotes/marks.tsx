// The marks of the report, one grammar: a status is a filled tag (never pressed), a citation is a numbered chip
// (yellow when its words were found, the small red triangle on a light red tint when it needs review), an action is a bordered
// button. Every mark has a shape and a word as well as a colour.
import type { ReactNode } from "react";
import type { Citation, SourceStatus } from "../../api/types";
import { Icon, type IconName } from "../../components/Icon";
import { STATUS_WORDS } from "../light/Strips";

export type CiteState = "found" | "review" | "pending";

/** Found, needs review, or changed by staff and not checked yet (neither). */
export function citeState(c: Pick<Citation, "check" | "reason">): CiteState {
  if (c.check === "verified") return "found";
  return c.reason === null ? "pending" : "review";
}

export const STATE_WORDS: Record<CiteState, string> = { found: "found word for word", review: "needs review", pending: "being checked" };

/** Why a citation needs review, as a label. */
export function reasonLabel(reason: string | null): string {
  switch (reason) {
    case "quote_not_found":
      return "Quote not in this section";
    case "quote_in_other_section":
      return "Quote is in another section";
    case "number_not_in_quote":
      return "Number not in the quote";
    case "section_not_found":
      return "Section not in the library";
    case "quote_too_short":
      return "Too short to check";
    case "not_read_this_run":
      return "Not read in this run";
    default:
      return "Needs review";
  }
}

type TagKind = "found" | "review" | "none" | "practice" | "edited" | "flag" | "done" | "pending" | "plain";

const TAG_ICONS: Partial<Record<TagKind, IconName>> = {
  found: "check",
  review: "tri",
  none: "none",
  practice: "practice",
  edited: "edited",
  flag: "flag",
  done: "check",
  pending: "dot",
};

/** A status: filled, short, never pressed. */
export function Tag({ kind = "plain", icon, children }: { kind?: TagKind; icon?: IconName | null; children: ReactNode }) {
  const glyph = icon === null ? null : (icon ?? TAG_ICONS[kind]);
  return (
    <span className={`qb-tag t-${kind}`}>
      {glyph && <Icon name={glyph} />}
      {children}
    </span>
  );
}

export function StatusTag({ status, words }: { status: SourceStatus; words?: string }) {
  return (
    <span className={`qb-tag t-plain${status === "in_force" ? "" : " is-warn"}`}>
      <Icon name={status} />
      {words ?? STATUS_WORDS[status]}
    </span>
  );
}

/** The dagger after a number, as the Word file writes it, [27†]: an older edition, proposed or repealed (daggerWords). */
export function Dagger() {
  return <span className="dagger">†</span>;
}

interface ChipProps {
  n: number;
  state: CiteState;
  /** The law's name, for the chip's name and title. */
  label: string;
  /** The source's status in words, when it is not in force. */
  qualifier?: string;
  /** Why the number carries the dagger (daggerWords), when its source is an older edition, proposed or repealed. */
  dagger?: string;
  on?: boolean;
  size?: "sm" | "md";
  onClick?: () => void;
}

/** A citation: its passage number on yellow, or the red triangle and number on the light red tint; pressing it opens the source. */
export function Chip({ n, state, label, qualifier, dagger, on = false, size = "sm", onClick }: ChipProps) {
  const name = `Citation ${n}, ${label}, ${STATE_WORDS[state]}${dagger ? `, ${dagger}` : qualifier ? `, ${qualifier}` : ""}`;
  const tip = dagger ? `${label}, ${dagger}: check the current law` : label;
  // The Word file's signs: [▲29] needs review, [12†] an older edition, proposed or repealed; any other source is a plain number.
  const body = (
    <>
      {state === "review" && <Icon name="tri" />}
      {state === "pending" && <Icon name="dot" />}
      {n}
      {dagger && <Dagger />}
    </>
  );
  const cls = `qb-ref is-${state}${on ? " is-on" : ""}${size === "md" ? " is-md" : ""}`;
  if (!onClick) {
    return (
      <span className={cls} role="img" aria-label={name} title={dagger ? tip : undefined}>
        {body}
      </span>
    );
  }
  return (
    <button
      type="button"
      className={cls}
      aria-label={`${name}. Open the source`}
      aria-pressed={on}
      title={tip}
      onClick={(e) => {
        e.stopPropagation();
        onClick();
      }}
    >
      {body}
    </button>
  );
}

/** A mark used as a key in the report's head: the small chip a kind of quote has in the text. */
export function KeyChip({ state }: { state: "found" | "review" }) {
  return (
    <span className={`qb-ref is-${state} is-key`} aria-hidden="true">
      <Icon name={state === "found" ? "check" : "tri"} />
    </span>
  );
}
