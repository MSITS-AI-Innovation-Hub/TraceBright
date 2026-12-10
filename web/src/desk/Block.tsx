// One part of the draft (a step, a paragraph or a bullet), its evidence line, and its tools.
import { memo, useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";
import type { Block as BlockData, Citation } from "../api/types";
import { citationMessage, editedWords, shortDate } from "../api/messages";
import { Icon, type IconName } from "../components/Icon";
import { chipLabel } from "../lib/draft";
import { missingNumbers } from "../lib/numbers";
import { hidePeek, showPeek } from "../lib/peek";

export const NOTE_HEADING = "Staff note";
/** A part with more than CHIPS_FOLD citations shows CHIPS_SHOWN and folds the rest. Those that need review always show. */
export const CHIPS_SHOWN = 4;
export const CHIPS_FOLD = 6;
/** Text longer than this shows its first lines until the reader asks for the rest. */
export const LONG_TEXT = 700;

export interface BlockActions {
  select: (blockId: string, index?: number) => void;
  openCitation: (blockId: string, index: number) => void;
  peekCitation: (citation: Citation) => void;
  openPractice: (blockId: string) => void;
  openFlag: (flagId: string) => void;
  edit: (blockId: string) => void;
  changeText: (blockId: string, text: string) => void;
  finishText: (blockId: string, text: string) => void;
  addAfter: (blockId: string, what: "step" | "note") => void;
  remove: (blockId: string) => void;
  /** Puts back the words TraceBright wrote, with their citations and check. */
  restore: (blockId: string) => void;
}

export interface BlockProps {
  block: BlockData;
  /** "7.6" for a step. */
  number: string | undefined;
  openFlags: number;
  firstFlag: string | null;
  /** The step shown in the light table. */
  selected: boolean;
  /** The citation shown in the light table, when this step is selected. */
  selectedCite: number;
  /** This block is the start of the trace to the item being decided. */
  traced: boolean;
  readOnly: boolean;
  finalized: boolean;
  editing: boolean;
  checkedAgain: boolean;
  canRestore: boolean;
  authorityExpected: boolean;
  /** The source's status in words, by section ref, when it is not in force. */
  qualifiers: ReadonlyMap<string, string>;
  lessonDate: string | null;
  actions: BlockActions;
  /** Quotes before this part in its section, so a landing section lights its quotes in order. */
  tickOffset?: number;
}

/** The small word a citation that needs review carries in the document. */
export function tickWord(reason: string | null): string {
  switch (reason) {
    case "quote_not_found":
    case "quote_in_other_section":
      return "not found";
    case "number_not_in_quote":
      return "number not in quote";
    case "section_not_found":
      return "section not in library";
    case "quote_too_short":
      return "too short to check";
    case "not_read_this_run":
      return "not read";
    default:
      return "needs review";
  }
}

/** Placeholders the writer left, "[to be set]", shown as blanks to fill. */
export function withBlanks(text: string): ReactNode[] {
  const out: ReactNode[] = [];
  const re = /\[([^\]]+)\]/g;
  let last = 0;
  for (let m = re.exec(text); m; m = re.exec(text)) {
    if (m.index > last) out.push(text.slice(last, m.index));
    out.push(
      <span key={m.index} className="blank">
        <span className="visually-hidden">[</span>
        {m[1]}
        <span className="visually-hidden">]</span>
      </span>,
    );
    last = m.index + m[0].length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

/** The glyph beside a step number, so a page can be scanned for what needs attention. */
export function stepMark(block: BlockData, openFlags: number): { icon: IconName; tone: string; word: string } | null {
  if (block.citations.some((c) => c.check !== "verified" && c.reason !== null)) return { icon: "miss", tone: "review", word: "Needs review" };
  if (openFlags > 0) return { icon: "flag", tone: "flag", word: "Item to decide" };
  if (block.basis === "none_identified") return { icon: "none", tone: "none", word: "No authority identified" };
  if (block.edited_by_staff) return { icon: "edited", tone: "edited", word: "Edited by staff" };
  if (block.basis === "practice_lesson") return { icon: "practice", tone: "practice", word: "MDRS practice" };
  if (block.citations.length) return { icon: "check", tone: "found", word: "Every quote found" };
  return null;
}

function reasonWords(c: Citation, text: string, quotes: string[]): string {
  if (c.reason === "number_not_in_quote") {
    const missing = missingNumbers(text, quotes);
    if (missing.length) return `The step says "${missing.join(", ")}", but the quoted source text does not.`;
  }
  return citationMessage(c.reason);
}

function visible(block: BlockData, all: boolean): { shown: number[]; hidden: number } {
  const every = block.citations.map((_, i) => i);
  if (all || block.citations.length <= CHIPS_FOLD) return { shown: every, hidden: 0 };
  const review = every.filter((i) => block.citations[i].check !== "verified");
  const room = Math.max(0, CHIPS_SHOWN - review.length);
  const verified = every.filter((i) => block.citations[i].check === "verified").slice(0, room);
  const shown = every.filter((i) => review.includes(i) || verified.includes(i));
  return { shown, hidden: every.length - shown.length };
}

const sourceOf = (ref: string) => ref.split("#")[0];

function Tick({ citation, index, blockId, pressed, traced, qualifier, actions, order }: {
  citation: Citation;
  index: number;
  order: number;
  blockId: string;
  pressed: boolean;
  traced: boolean;
  qualifier: string;
  actions: BlockActions;
}) {
  const ok = citation.check === "verified";
  // Added or changed by staff and not checked by the server yet: neither found nor not found.
  const pending = !ok && citation.reason === null;
  const label = chipLabel(citation);
  const word = ok ? "found word for word" : pending ? "checking…" : tickWord(citation.reason);
  return (
    <button
      type="button"
      style={{ "--i": Math.min(order, 16) } as CSSProperties}
      className={`tick${ok ? "" : pending ? " is-pending" : " is-miss"}`}
      aria-pressed={pressed}
      aria-label={`Citation, ${label}, ${ok ? "found word for word" : pending ? "being checked" : word === "needs review" ? "needs review" : `needs review, ${word}`}`}
      title={citation.label}
      data-trace-from={traced ? (ok ? "cite" : "miss") : undefined}
      onClick={(e) => {
        e.stopPropagation();
        hidePeek();
        actions.openCitation(blockId, index);
      }}
      onPointerEnter={(e) => {
        if (e.pointerType === "touch") return;
        showPeek(e.currentTarget, citation, qualifier);
        actions.peekCitation(citation);
      }}
      onPointerLeave={(e) => hidePeek(e.currentTarget)}
      onFocus={(e) => {
        if (!e.currentTarget.matches(":focus-visible")) return;
        showPeek(e.currentTarget, citation, qualifier);
        actions.peekCitation(citation);
      }}
      onBlur={(e) => hidePeek(e.currentTarget)}
      onKeyDown={(e) => e.key === "Escape" && hidePeek()}
    >
      <Icon name={ok ? "check" : pending ? "dot" : "miss"} />
      <span>{label}</span>
      {!ok && <span className="tick-word">{word}</span>}
    </button>
  );
}

function Evidence(props: BlockProps & { showAll: boolean; onShowAll: (all: boolean) => void }) {
  const { block, actions, selected, selectedCite, qualifiers, readOnly, finalized } = props;
  const { shown, hidden } = visible(block, props.showAll || selected);
  // Ticks grouped by source, each group followed by the source's status when it is not in force.
  const groups: { source: string; items: number[] }[] = [];
  for (const i of shown) {
    const source = sourceOf(block.citations[i].section_ref);
    const last = groups[groups.length - 1];
    if (last && last.source === source) last.items.push(i);
    else groups.push({ source, items: [i] });
  }
  const isNote = block.heading === NOTE_HEADING && block.kind === "paragraph";
  if (isNote) return null;
  const parts: ReactNode[] = groups.map((g, k) => {
    const qualifier = qualifiers.get(block.citations[g.items[0]].section_ref) ?? "";
    return (
      <span className="tg" key={`g${k}`}>
        {g.items.map((i) => (
          <Tick
            key={i}
            citation={block.citations[i]}
            index={i}
            blockId={block.block_id}
            pressed={selected && selectedCite === i}
            traced={selected && selectedCite === i}
            qualifier={qualifier}
            actions={actions}
            order={(props.tickOffset ?? 0) + i}
          />
        ))}
        {qualifier && (
          <span className="qual" aria-hidden="true">
            {qualifier}
          </span>
        )}
      </span>
    );
  });
  if (hidden > 0 || (props.showAll && block.citations.length > CHIPS_FOLD)) {
    parts.push(
      <button key="more" type="button" className="more-ticks" aria-expanded={props.showAll} onClick={(e) => {
        e.stopPropagation();
        props.onShowAll(!props.showAll);
      }}>
        {props.showAll ? "Show fewer sources" : `Show ${hidden} more ${hidden === 1 ? "source" : "sources"}`}
      </button>,
    );
  }
  if (block.basis === "none_identified" && props.authorityExpected) {
    parts.push(
      <span key="none" className="mk mk-none" role="note" aria-label="No authority identified">
        <Icon name="none" />
        No authority identified
      </span>,
    );
  }
  if (block.basis === "practice_lesson") {
    const words = `MDRS practice, from a staff edit${props.lessonDate ? ` on ${shortDate(props.lessonDate)}` : ""}`;
    parts.push(
      <button key="practice" type="button" className="mk mk-practice" onClick={(e) => {
        e.stopPropagation();
        actions.openPractice(block.block_id);
      }}>
        <Icon name="practice" />
        {words}
      </button>,
    );
  }
  if (block.edited_by_staff) {
    const words = editedWords(props.checkedAgain, block.citations);
    parts.push(
      <span key="edited" className="mk mk-edited" role="note" aria-label={words}>
        <Icon name="edited" />
        {words}
      </span>,
    );
  }
  if (props.openFlags > 0 && props.firstFlag) {
    const n = props.openFlags;
    parts.push(
      finalized ? (
        <span key="flag" className="fl-link is-done">
          <Icon name="flag" />
          {n === 1 ? "1 open item, listed in section 12" : `${n} open items, listed in section 12`}
        </span>
      ) : readOnly ? (
        <span key="flag" className="fl-link is-done">
          <Icon name="flag" />
          {n === 1 ? "1 item to decide" : `${n} items to decide`}
        </span>
      ) : (
        <button key="flag" type="button" className="fl-link" onClick={(e) => {
          e.stopPropagation();
          actions.openFlag(props.firstFlag!);
        }}>
          <Icon name="flag" />
          {n === 1 ? "1 item to decide" : `${n} items to decide`}
        </button>
      ),
    );
  }
  if (parts.length === 0) return null;
  return <div className="ev">{parts}</div>;
}

function BlockMenu({ blockId, name, kindWord, canRestore, actions }: { blockId: string; name: string; kindWord: string; canRestore: boolean; actions: BlockActions }) {
  const [open, setOpen] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const wrap = useRef<HTMLDivElement>(null);
  const toggle = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => {
      if (!wrap.current?.contains(e.target as Node)) {
        setOpen(false);
        setConfirming(false);
      }
    };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [open]);

  const done = () => {
    setOpen(false);
    setConfirming(false);
  };
  const item = (icon: IconName, words: string, run: () => void, danger = false, first = false) => (
    <button type="button" role="menuitem" className={`menu-row${danger ? " is-danger" : ""}`} autoFocus={first} onClick={run}>
      <Icon name={icon} />
      {words}
    </button>
  );

  return (
    <div
      className="blk-menu"
      ref={wrap}
      onClick={(e) => e.stopPropagation()}
      onKeyDown={(e) => {
        if (e.key === "Escape" && open) {
          e.stopPropagation();
          done();
          toggle.current?.focus();
        }
      }}
    >
      <button
        ref={toggle}
        type="button"
        className="tool"
        aria-label={`Change ${name}`}
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => {
          setOpen((o) => !o);
          setConfirming(false);
        }}
      >
        <Icon name="more" />
      </button>
      {open && (
        <div className="pop-menu" role="menu" aria-label={`Change ${name}`}>
          {confirming ? (
            <>
              <p className="pop-question">Delete this {kindWord}?</p>
              {item("trash", "Delete", () => {
                done();
                actions.remove(blockId);
              }, true, true)}
              {item("back", "Keep it", done)}
            </>
          ) : (
            <>
              {item("plus", "Add a step below", () => {
                done();
                actions.addAfter(blockId, "step");
              }, false, true)}
              {item("note", "Add a note", () => {
                done();
                actions.addAfter(blockId, "note");
              })}
              {canRestore &&
                item("undo", "Put back TraceBright’s words", () => {
                  done();
                  actions.restore(blockId);
                })}
              {item("trash", `Delete ${kindWord}`, () => setConfirming(true), true)}
            </>
          )}
        </div>
      )}
    </div>
  );
}

function Editor({ value, label, placeholder, onChange, onDone }: { value: string; label: string; placeholder: string; onChange: (v: string) => void; onDone: (v: string) => void }) {
  const box = useRef<HTMLTextAreaElement>(null);
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${el.scrollHeight + 2}px`;
  }, [value]);
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    el.focus({ preventScroll: true });
    el.setSelectionRange(el.value.length, el.value.length);
  }, []);
  return (
    <div className="editor" onClick={(e) => e.stopPropagation()}>
      <textarea
        ref={box}
        aria-label={label}
        value={value}
        placeholder={placeholder}
        rows={2}
        spellCheck
        onChange={(e) => onChange(e.target.value)}
        onBlur={(e) => onDone(e.currentTarget.value)}
        onKeyDown={(e) => {
          if (e.key === "Escape" || (e.key === "Enter" && !e.shiftKey)) {
            e.preventDefault();
            e.stopPropagation();
            onDone(e.currentTarget.value);
          }
        }}
      />
      <p className="editor-row">
        <button type="button" className="btn btn-sm btn-primary" onMouseDown={(e) => e.preventDefault()} onClick={() => onDone(box.current?.value ?? value)}>
          Done
        </button>
        <span className="hint">Saved as you type. Quotes are checked again when it saves.</span>
      </p>
    </div>
  );
}

function BlockView(props: BlockProps) {
  const { block, number, selected, readOnly, editing, actions } = props;
  const [showAll, setShowAll] = useState(false);
  const [whole, setWhole] = useState(false);
  const isNote = block.heading === NOTE_HEADING && block.kind === "paragraph";
  const kindWord = isNote ? "note" : block.kind === "paragraph" ? "paragraph" : block.kind;
  const label = isNote ? "Staff note" : number ? `Step ${number}` : `${kindWord[0].toUpperCase()}${kindWord.slice(1)} ${block.block_id}`;
  const opening = block.text.split(/\s+/).slice(0, 6).join(" ");
  const name = number ? `step ${number}` : `${isNote ? "staff note" : kindWord} “${opening}…”`;
  const isLong = block.text.length > LONG_TEXT;
  const mark = block.kind === "step" ? stepMark(block, props.openFlags) : null;
  const notVerified = block.citations.map((c, i) => ({ c, i })).filter(({ c }) => c.check !== "verified" && c.reason !== null);

  return (
    <>
      {block.heading && !isNote && <h3 className="sub-h">{block.heading}</h3>}
      <div
        id={`block-${block.block_id}`}
        className={`blk blk-${block.kind}${isNote ? " blk-note" : ""}${selected ? " is-sel" : ""}${editing ? " is-editing" : ""}`}
        data-block={block.block_id}
        data-trace-from={props.traced ? "item" : undefined}
        tabIndex={-1}
        onClick={() => {
          if (editing || window.getSelection()?.toString()) return;
          actions.select(block.block_id);
        }}
        onDoubleClick={() => !readOnly && !editing && actions.edit(block.block_id)}
      >
        {number && (
          <span className="blk-n">
            {number}
            {mark && (
              <span className={`blk-mark tone-${mark.tone}`} title={mark.word}>
                <Icon name={mark.icon} />
              </span>
            )}
          </span>
        )}
        {block.kind === "bullet" && <span className="bullet" aria-hidden="true" />}
        <div className="blk-body">
          {isNote && <p className="note-label">Staff note</p>}
          {editing ? (
            <Editor
              value={block.text}
              label={`${label} text`}
              placeholder={isNote ? "Type the note" : "Type the step"}
              onChange={(text) => actions.changeText(block.block_id, text)}
              onDone={(text) => actions.finishText(block.block_id, text)}
            />
          ) : (
            <p className={`blk-text${isLong && !whole ? " is-clamped" : ""}${block.text ? "" : " is-empty"}`}>
              {block.text ? withBlanks(block.text) : isNote ? "Empty note" : "Empty step"}
            </p>
          )}
          {isLong && !editing && (
            <button type="button" className="link-btn text-toggle" aria-expanded={whole} onClick={(e) => {
              e.stopPropagation();
              setWhole((w) => !w);
            }}>
              {whole ? "Show less" : `Show all of this ${kindWord === "bullet" ? "item" : kindWord}`}
            </button>
          )}
          {!editing && <Evidence {...props} showAll={showAll} onShowAll={setShowAll} />}
          {!editing &&
            notVerified.map(({ c, i }) => (
              <p key={i} className="why">
                <Icon name="miss" />
                <span>
                  <b>{chipLabel(c)}:</b> {reasonWords(c, block.text, block.citations.map((x) => x.quote))}
                </span>
              </p>
            ))}
        </div>
        {!readOnly && !editing && (
          <div className="blk-tools">
            <button type="button" className="tool tool-edit" aria-label={`Edit ${name}`} onClick={(e) => {
              e.stopPropagation();
              actions.edit(block.block_id);
            }}>
              <Icon name="pencil" />
              <span aria-hidden="true">Edit</span>
            </button>
            <BlockMenu blockId={block.block_id} name={name} kindWord={kindWord} canRestore={props.canRestore} actions={actions} />
          </div>
        )}
      </div>
    </>
  );
}

export const Block = memo(BlockView);
