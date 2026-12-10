// One part of the report: its words with a numbered chip for each citation, the quoted words beside it with the
// law's name (up to three, one that needs review always among them, the rest folded into "+n more"), its tags, and
// its actions in one row under the words, shown only while the part is in focus. The row's room is always kept,
// so nothing moves when focus changes.
import { memo, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import type { Block, Flag } from "../../api/types";
import { shortDate } from "../../api/messages";
import { Icon, type IconName } from "../../components/Icon";
import { chipLabel } from "../../lib/draft";
import { withBlanks } from "../Block";
import { ITEM_NAMES } from "../light/Decide";
import { Chip, citeState, Dagger, Tag } from "./marks";
import { isNote } from "./useReviewDraft";

export const QUOTES_SHOWN = 3;

export interface PartActions {
  focus: (blockId: string) => void;
  openCite: (blockId: string, index: number, trigger: HTMLElement | null) => void;
  openFlag: (flagId: string, trigger: HTMLElement | null) => void;
  openBasis: (blockId: string, what: "practice" | "edited" | "none", trigger: HTMLElement | null) => void;
  openDefault: (blockId: string, trigger: HTMLElement | null) => void;
  edit: (blockId: string) => void;
  changeText: (blockId: string, text: string) => void;
  finishEdit: (blockId: string, keep: boolean) => void;
  addAfter: (blockId: string, what: "step" | "note") => void;
  restore: (blockId: string) => void;
  remove: (blockId: string) => void;
}

interface Props {
  block: Block;
  /** "7.6" for a step. */
  number: string | undefined;
  /** "Step 7.6", "Section 3, item 2". */
  where: string;
  /** The passage number of each citation, in order. */
  nums: number[];
  qualifiers: ReadonlyMap<string, string>;
  /** Why a citation carries the dagger, by section: its source is an older edition, proposed or repealed. */
  daggers: ReadonlyMap<string, string>;
  flags: Flag[];
  cur: boolean;
  /** The part that takes Tab when no part is in focus. */
  tabbable: boolean;
  /** The citation open over the quotes column, when it is one of this part's. */
  openCite: number;
  editing: boolean;
  finalized: boolean;
  checkedAgain: boolean;
  canRestore: boolean;
  authorityExpected: boolean;
  lessonDate: string | null;
  offersAssist: boolean;
  act: PartActions;
}

/** The quotes shown beside a part: every one that needs review first, then found ones, three at most, in their order. */
export function shownQuotes(block: Block): number[] {
  const all = block.citations.map((_, i) => i);
  const review = all.filter((i) => citeState(block.citations[i]) !== "found");
  const found = all.filter((i) => citeState(block.citations[i]) === "found");
  return [...review, ...found].slice(0, QUOTES_SHOWN).sort((a, b) => a - b);
}

function Editor({ value, label, placeholder, onChange, onDone }: { value: string; label: string; placeholder: string; onChange: (v: string) => void; onDone: (keep: boolean) => void }) {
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
    <textarea
      ref={box}
      className="qb-edit"
      aria-label={label}
      value={value}
      placeholder={placeholder}
      rows={2}
      spellCheck
      onClick={(e) => e.stopPropagation()}
      onChange={(e) => onChange(e.target.value)}
      onKeyDown={(e) => {
        if (e.key === "Enter" && !e.shiftKey) {
          e.preventDefault();
          e.stopPropagation();
          onDone(true);
        } else if (e.key === "Escape") {
          e.preventDefault();
          e.stopPropagation();
          onDone(false);
        }
      }}
    />
  );
}

function More({ blockId, name, kindWord, canRestore, act }: { blockId: string; name: string; kindWord: string; canRestore: boolean; act: PartActions }) {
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
  const item = (icon: IconName, words: string, run: () => void, first = false) => (
    <button type="button" role="menuitem" className="menu-row" autoFocus={first} onClick={run}>
      <Icon name={icon} />
      {words}
    </button>
  );
  return (
    <div
      className="qb-more"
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
      <button ref={toggle} type="button" className="btn btn-sm btn-icon" aria-label={`More for ${name}`} aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        <Icon name="more" />
      </button>
      {open && (
        <div className="pop-menu" role="menu" aria-label={`More for ${name}`}>
          {confirming ? (
            <>
              <p className="pop-question">Delete this {kindWord}?</p>
              {item("trash", "Delete", () => {
                done();
                act.remove(blockId);
              }, true)}
              {item("back", "Keep it", done)}
            </>
          ) : (
            <>
              {item("plus", "Add a step below", () => {
                done();
                act.addAfter(blockId, "step");
              }, true)}
              {item("note", "Add a note", () => {
                done();
                act.addAfter(blockId, "note");
              })}
              {canRestore &&
                item("undo", "Put back TraceBright’s words", () => {
                  done();
                  act.restore(blockId);
                })}
              {item("trash", `Delete ${kindWord}`, () => setConfirming(true))}
            </>
          )}
        </div>
      )}
    </div>
  );
}

function PartView(p: Props) {
  const { block, act, cur, editing, finalized } = p;
  const id = block.block_id;
  const note = isNote(block);
  const kindWord = note ? "note" : block.kind === "paragraph" ? "paragraph" : block.kind;
  const open = p.flags.filter((f) => !f.resolved);
  const cites = block.citations;
  const shown = shownQuotes(block);
  const rest = cites.map((_, i) => i).filter((i) => !shown.includes(i));
  const chip = (i: number, size: "sm" | "md" = "sm") => (
    <Chip
      key={i}
      n={p.nums[i]}
      state={citeState(cites[i])}
      label={chipLabel(cites[i])}
      qualifier={p.qualifiers.get(cites[i].section_ref)}
      dagger={p.daggers.get(cites[i].section_ref)}
      on={p.openCite === i}
      size={size}
      onClick={() => act.openCite(id, i, document.activeElement as HTMLElement)}
    />
  );

  const tags: ReactNode[] = [];
  if (rest.length) {
    tags.push(
      <span key="more" className="qb-also">
        <span className="num">+{rest.length} more</span>
        {rest.map((i) => chip(i))}
      </span>,
    );
  }
  if (block.basis === "none_identified" && p.authorityExpected && !note) tags.push(<Tag key="none" kind="none">No authority identified</Tag>);
  if (block.basis === "practice_lesson") {
    tags.push(
      <span key="practice" className="qb-tagged">
        <Tag kind="practice">MDRS practice</Tag>
        {p.lessonDate && <span>{shortDate(p.lessonDate)}</span>}
      </span>,
    );
  }
  if (block.edited_by_staff && !note) {
    tags.push(
      <span key="edited" className="qb-tagged">
        <Tag kind="edited">Edited by staff</Tag>
        {cites.length > 0 && (
          // Both words hold the same room, so the column does not rewrap when the check returns.
          <span className="qb-swap">
            <span hidden={!p.checkedAgain || undefined} aria-hidden={!p.checkedAgain || undefined}>
              re-checked
            </span>
            <span hidden={p.checkedAgain || undefined} aria-hidden={p.checkedAgain || undefined}>
              not yet re-checked
            </span>
          </span>
        )}
      </span>,
    );
  }
  if (open.length) {
    tags.push(
      <span key="flag" className="qb-tagged">
        <Tag kind="flag">To decide</Tag>
        <span>{Array.from(new Set(open.map((f) => ITEM_NAMES[f.type]))).join(", ")}</span>
      </span>,
    );
  } else if (p.flags.length) tags.push(<Tag key="done" kind="done">Resolved</Tag>);

  const actions: ReactNode[] = [];
  if (cur && !editing) {
    const trigger = () => document.activeElement as HTMLElement;
    if (!finalized && open.length)
      actions.push(
        <button key="decide" type="button" className="btn btn-sm btn-primary" onClick={(e) => (e.stopPropagation(), act.openFlag(open[0].flag_id, trigger()))}>
          Decide{open.length > 1 ? ` ${open.length}` : ""}
        </button>,
      );
    if (cites.length)
      actions.push(
        <button key="open" type="button" className="btn btn-sm" onClick={(e) => (e.stopPropagation(), act.openCite(id, cites.findIndex((c) => citeState(c) === "review") >= 0 ? cites.findIndex((c) => citeState(c) === "review") : 0, trigger()))}>
          Open source <kbd aria-hidden="true">↵</kbd>
        </button>,
      );
    if (p.offersAssist)
      actions.push(
        <button key="assist" type="button" className="btn btn-sm" onClick={(e) => (e.stopPropagation(), act.openBasis(id, "none", trigger()))}>
          Look for a source
        </button>,
      );
    if (block.basis === "practice_lesson")
      actions.push(
        <button key="practice" type="button" className="btn btn-sm" onClick={(e) => (e.stopPropagation(), act.openBasis(id, "practice", trigger()))}>
          Staff edit
        </button>,
      );
    if (block.edited_by_staff && !note && p.canRestore)
      actions.push(
        <button key="edited" type="button" className="btn btn-sm" onClick={(e) => (e.stopPropagation(), act.openBasis(id, "edited", trigger()))}>
          What changed
        </button>,
      );
    if (!finalized) {
      actions.push(
        <button key="edit" type="button" className="btn btn-sm" onClick={(e) => (e.stopPropagation(), act.edit(id))}>
          Edit <kbd aria-hidden="true">E</kbd>
        </button>,
      );
      actions.push(<More key="more" blockId={id} name={p.where} kindWord={kindWord} canRestore={p.canRestore} act={act} />);
    }
  }

  return (
    <div
      id={`block-${id}`}
      className={`qb-part k-${block.kind}${note ? " is-note" : ""}${cur ? " is-cur" : ""}${editing ? " is-editing" : ""}`}
      data-block={id}
      tabIndex={p.tabbable ? 0 : -1}
      aria-label={p.where}
      onClick={() => {
        if (editing || window.getSelection()?.toString()) return;
        act.focus(id);
      }}
      onDoubleClick={() => !finalized && !editing && act.edit(id)}
    >
      <span className="p-no num" aria-hidden={block.kind !== "step" || undefined}>
        {block.kind === "step" ? p.number : block.kind === "bullet" ? "•" : ""}
      </span>
      <div className="p-main">
        {note ? <p className="p-h">Staff note</p> : block.heading && <h3 className="p-h">{block.heading}</h3>}
        {editing ? (
          <Editor
            value={block.text}
            label={`Words of ${p.where}`}
            placeholder={note ? "Type the note" : "Type the step"}
            onChange={(text) => act.changeText(id, text)}
            onDone={(keep) => act.finishEdit(id, keep)}
          />
        ) : (
          <p className={`p-text${block.text ? "" : " is-empty"}`}>
            <span className="txt">{block.text ? withBlanks(block.text) : note ? "Empty note" : "Empty step"}</span>
            {cites.length > 0 && <span className="refs">{cites.map((_, i) => chip(i))}</span>}
          </p>
        )}
        <div className="p-acts" role="group" aria-label={`Actions for ${p.where}`}>
          {editing ? (
            <p className="qb-editbar">
              <span>Editing {p.where}</span>
              <span aria-hidden="true">
                <kbd>Enter</kbd> done
              </span>
              <span aria-hidden="true">
                <kbd>Esc</kbd> cancel
              </span>
              <button type="button" className="btn btn-sm btn-primary" onMouseDown={(e) => e.preventDefault()} onClick={(e) => (e.stopPropagation(), act.finishEdit(id, true))}>
                Done
              </button>
            </p>
          ) : (
            actions
          )}
        </div>
      </div>
      <div className="p-notes">
        {shown.map((i) => {
          const c = cites[i];
          const state = citeState(c);
          const q = p.qualifiers.get(c.section_ref);
          const dagger = p.daggers.get(c.section_ref);
          return (
            <button
              key={i}
              type="button"
              className={`qb-note is-${state}${p.openCite === i ? " is-on" : ""}`}
              aria-label={`Quote ${p.nums[i]}, ${chipLabel(c)}, ${state === "found" ? "found word for word" : state === "review" ? "needs review" : "being checked"}${dagger ? `, ${dagger}` : ""}. Open the source`}
              onClick={(e) => {
                e.stopPropagation();
                act.openCite(id, i, e.currentTarget);
              }}
            >
              <span className="nt-in">
                <span className={`qb-ref is-${state}`} aria-hidden="true">
                  {state === "review" && <Icon name="tri" />}
                  {state === "pending" && <Icon name="dot" />}
                  {p.nums[i]}
                  {dagger && <Dagger />}
                </span>
                <b>{chipLabel(c)}</b>
                {state === "review" && <Tag kind="review">Needs review</Tag>}
                {state === "pending" && <Tag kind="pending">Being checked</Tag>}
                {q && <i className="qb-qual">{q}</i>}“{c.quote}”
              </span>
            </button>
          );
        })}
        {tags.length > 0 && <div className="p-tags">{tags}</div>}
      </div>
    </div>
  );
}

export const Part = memo(PartView);
