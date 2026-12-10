// The document sheet: the MDRS template, filled in place as sections are written.
import { memo, useMemo, type ReactNode } from "react";
import type { Draft, Flag } from "../api/types";
import { FLAG_GROUPS, flagWords } from "../api/messages";
import { Icon, type IconName } from "../components/Icon";
import { needsAttention, places, stepNumbers } from "../lib/draft";
import { TEMPLATE, WRITTEN_LAST } from "../lib/template";
import { Block, type BlockActions } from "./Block";

export const FLAG_ICONS: Record<Flag["type"], IconName> = {
  citation_not_verified: "miss",
  number_not_in_quote: "number",
  conflicting_reference: "conflict",
  outdated_reference: "old_edition",
  missing_reference: "none",
  open_question: "question",
  thin_coverage: "thin",
};

export function GhostSection({ number, note }: { number: number; note?: string }) {
  return (
    <section className="sec is-ghost" id={`sec-${number}`} aria-labelledby={`h-${number}`} data-section={number}>
      <h2 className="sec-h" id={`h-${number}`}>
        <span className="sec-n">{number}</span>
        <span>{TEMPLATE[number - 1]}</span>
        {note && <span className="sec-note">{note}</span>}
      </h2>
    </section>
  );
}

export interface SheetState {
  /** The step shown in the light table, and the citation within it. */
  selected: { blockId: string; index: number } | null;
  /** The step joined by the trace to the item being decided. */
  traced: string | null;
  editing: string | null;
  filter: "all" | "review";
}

interface SectionsProps {
  draft: Draft | null;
  /** Section numbers to show filled. Others show as the empty template. */
  ready: number[];
  /** Ghost rows say quietly that 3 and 12 come last. */
  live: boolean;
  readOnly: boolean;
  finalized: boolean;
  state: SheetState;
  qualifiers: ReadonlyMap<string, string>;
  lessonDates: ReadonlyMap<string, string | null>;
  /** Words of each part as the server last checked them. */
  rechecked: ReadonlyMap<string, string>;
  /** Words TraceBright wrote, to tell which parts staff changed. */
  originalText: ReadonlyMap<string, string>;
  actions: BlockActions;
  flagActions?: FlagActions;
  /** Section 12 while the run works: what is listed so far. */
  staffSection?: ReactNode;
  /** Sections that land while the page watches: they set into the page, their found quotes lighting in turn. */
  landing?: ReadonlySet<number>;
}

/** The 12 sections in order: written ones filled, the rest as the empty template. */
export const Sections = memo(function Sections(props: SectionsProps) {
  const { draft, ready, state } = props;
  const numbers = useMemo(() => (draft ? stepNumbers(draft) : new Map<string, string>()), [draft]);
  const flagsByBlock = useMemo(() => {
    const m = new Map<string, Flag[]>();
    for (const f of draft?.flags ?? []) {
      if (f.resolved || !f.block_id) continue;
      m.set(f.block_id, [...(m.get(f.block_id) ?? []), f]);
    }
    return m;
  }, [draft?.flags]);
  const reviewing = state.filter === "review";

  return (
    <div className="secs">
      {TEMPLATE.map((_, i) => {
        const n = i + 1;
        const section = draft?.sections.find((s) => s.number === n);
        if (!section || !ready.includes(n)) {
          return <GhostSection key={n} number={n} note={props.live && WRITTEN_LAST.has(n) ? "Written last, from the others" : undefined} />;
        }
        const blocks = reviewing ? section.blocks.filter((b) => needsAttention(draft!, b)) : section.blocks;
        if (reviewing && blocks.length === 0 && n !== 12) return null;
        return (
          <section key={n} className={`sec is-ready${props.landing?.has(n) ? " is-landing" : ""}`} id={`sec-${n}`} aria-labelledby={`h-${n}`} data-section={n}>
            <h2 className="sec-h" id={`h-${n}`} tabIndex={-1}>
              <span className="sec-n">{n}</span>
              <span>{section.title}</span>
            </h2>
            <div className="sec-body">
              {blocks.map((block, bi) => {
                const flags = flagsByBlock.get(block.block_id);
                const before = blocks.slice(0, bi).reduce((k, b) => k + b.citations.length, 0);
                const selected = state.selected?.blockId === block.block_id;
                const original = props.originalText.get(block.block_id);
                return (
                  <Block
                    key={block.block_id}
                    block={block}
                    number={numbers.get(block.block_id)}
                    openFlags={flags?.length ?? 0}
                    firstFlag={flags?.[0]?.flag_id ?? null}
                    selected={selected}
                    selectedCite={selected ? state.selected!.index : -1}
                    traced={state.traced === block.block_id}
                    readOnly={props.readOnly}
                    finalized={props.finalized}
                    editing={state.editing === block.block_id}
                    checkedAgain={props.rechecked.get(block.block_id) === block.text}
                    canRestore={original !== undefined && original !== block.text}
                    authorityExpected={n !== 1}
                    qualifiers={props.qualifiers}
                    lessonDate={props.lessonDates.get(block.block_id) ?? block.lesson_date ?? null}
                    actions={props.actions}
                    tickOffset={before}
                  />
                );
              })}
              {n === 12 && draft && (props.staffSection ?? <StaffReview draft={draft} readOnly={props.readOnly} finalized={props.finalized} actions={props.flagActions} />)}
            </div>
          </section>
        );
      })}
    </div>
  );
});

export interface FlagActions {
  decide: (flagId: string) => void;
  goTo: (blockId: string) => void;
  reopen: (flagId: string) => void;
}


/** Section 12: every item for staff, grouped so the ones that decide whether a step can be relied on come first. */
function StaffReview({ draft, readOnly, finalized, actions }: { draft: Draft; readOnly: boolean; finalized: boolean; actions?: FlagActions }) {
  const open = draft.flags.filter((f) => !f.resolved);
  const resolved = draft.flags.filter((f) => f.resolved);
  const named = places(draft);
  const item = (flag: Flag) => {
    const at = flag.block_id ? (named.get(flag.block_id) ?? null) : null;
    return (
      <li key={flag.flag_id} id={`flag-${flag.flag_id}`} className={`fl${flag.resolved ? " is-res" : ""}`} tabIndex={-1}>
        <Icon name={flag.resolved ? "check" : FLAG_ICONS[flag.type]} />
        <div>
          <p className="fl-text">{flagWords(flag.text)}</p>
          {flag.resolved && flag.resolution_note && <p className="fl-note">Note: {flag.resolution_note}</p>}
          <p className="fl-meta">
            <span>{flag.raised_by === "code" ? "Raised by the citation check" : "Raised while writing"}</span>
            {at && flag.block_id && actions && (
              <button type="button" className="link-btn" onClick={() => actions.goTo(flag.block_id!)}>
                Go to {at[0].toLowerCase()}{at.slice(1)}
              </button>
            )}
            {!readOnly && actions && !flag.resolved && (
              <button type="button" className="link-btn" onClick={() => actions.decide(flag.flag_id)}>
                Decide
              </button>
            )}
            {!readOnly && actions && flag.resolved && (
              <button type="button" className="link-btn" onClick={() => actions.reopen(flag.flag_id)}>
                Reopen
              </button>
            )}
            {finalized && !flag.resolved && <span>Open at finalizing</span>}
          </p>
        </div>
      </li>
    );
  };
  return (
    <div className="staff">
      <p className="staff-lede">
        {open.length === 0
          ? "Nothing is left to decide."
          : `${open.length} of ${draft.flags.length} ${draft.flags.length === 1 ? "item is" : "items are"} open. They stay here and in the Word file until staff decide them.`}
      </p>
      {FLAG_GROUPS.map((group) => {
        const items = open.filter((f) => f.type === group.type);
        if (items.length === 0) return null;
        return (
          <section key={group.type} className="fl-group" aria-labelledby={`flags-${group.type}`}>
            <h3 className="fl-group-h" id={`flags-${group.type}`}>
              {group.title} <span className="num">{items.length}</span>
              {group.first && <span className="check-first">Check first</span>}
            </h3>
            <p className="fl-hint">{group.hint}</p>
            <ul className="fl-list">{items.map(item)}</ul>
          </section>
        );
      })}
      {resolved.length > 0 && (
        <details className="fl-resolved">
          <summary>
            <Icon name="chevron" />
            Resolved ({resolved.length})
          </summary>
          <ul className="fl-list">{resolved.map(item)}</ul>
        </details>
      )}
    </div>
  );
}
