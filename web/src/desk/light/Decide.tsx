// Deciding the open items one at a time, most important first. R resolves, E edits the step,
// J and K move to the next and previous item.
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import type { Block, Draft, Flag } from "../../api/types";
import { FLAG_GROUPS, flagWords } from "../../api/messages";
import { Icon } from "../../components/Icon";
import { closestWords, diffWords, type Diffed } from "../../lib/compare";
import { allBlocks, chipLabel } from "../../lib/draft";
import { findQuote } from "../../lib/quote";
import { useSection } from "../../lib/sections";
import { FLAG_ICONS } from "../Sheet";

export const ITEM_NAMES: Record<Flag["type"], string> = {
  citation_not_verified: "Quote not found",
  number_not_in_quote: "Number not in the quote",
  conflicting_reference: "Sources disagree",
  outdated_reference: "Possibly outdated",
  missing_reference: "No authority found",
  open_question: "Question for staff",
  thin_coverage: "Little found",
};

const NOTE_HINTS: Record<Flag["type"], string> = {
  citation_not_verified: "Wording checked in the source…",
  number_not_in_quote: "The number is in the next paragraph…",
  conflicting_reference: "Rule 1.1.4 is the right number…",
  outdated_reference: "Checked the current edition…",
  missing_reference: "None needed, this is MDRS practice…",
  open_question: "Your answer, or who you asked…",
  thin_coverage: "Enough for this procedure…",
};

/** Every item, open or not, in the order staff should work through them. */
export function itemOrder(draft: Draft): Flag[] {
  const position = new Map(allBlocks(draft).map((b, i) => [b.block_id, i]));
  const groups = FLAG_GROUPS.map((g) => g.type);
  const where = (f: Flag) => (f.block_id && position.has(f.block_id) ? position.get(f.block_id)! : Number.MAX_SAFE_INTEGER);
  const group = (f: Flag) => (groups.indexOf(f.type) < 0 ? groups.length : groups.indexOf(f.type));
  return draft.flags
    .map((f, i) => ({ f, i }))
    .sort((a, b) => group(a.f) - group(b.f) || where(a.f) - where(b.f) || a.i - b.i)
    .map(({ f }) => f);
}

/** The citation an item is about: one that failed, else one its words name, else the part's first. */
export function citationFor(flag: Flag, block: Block | undefined): number {
  if (!block || block.citations.length === 0) return -1;
  const failed = block.citations.findIndex((c) => c.check !== "verified");
  if (failed >= 0) return failed;
  const named = block.citations.findIndex((c) => flag.text.includes(chipLabel(c)));
  return named >= 0 ? named : 0;
}

const words = (list: Diffed[]) =>
  list.map((w, i) => (
    <span key={i}>
      {i > 0 && " "}
      {w.same ? w.word : <span className="d">{w.word}</span>}
    </span>
  ));

function Compare({ block, index, runId, onOpen, onUseWords }: { block: Block; index: number; runId: string; onOpen: () => void; onUseWords?: (words: string) => void }) {
  const c = block.citations[index];
  const section = useSection(c.section_ref, runId);
  if (section === undefined) {
    return (
      <div className="cmp" aria-busy="true">
        <span className="skel" style={{ width: "90%" }} />
        <span className="skel" style={{ width: "70%" }} />
      </div>
    );
  }
  const range = section ? (findQuote(section.text, c.quote) ?? closestWords(section.text, c.quote)) : null;
  const diff = range && section ? diffWords(c.quote, section.text.slice(range[0], range[1])) : null;
  return (
    <div className="cmp">
      <div>
        <h4>The draft quoted</h4>
        <p>“{diff ? words(diff.a) : c.quote}”</p>
      </div>
      {diff ? (
        <div>
          <h4>The closest words in the section</h4>
          <p>“{words(diff.b)}”</p>
        </div>
      ) : (
        <p className="legend">{section ? "No passage in the section is close to these words." : "This section is not in the TraceBright library."}</p>
      )}
      <p className="legend">
        {diff && "Words that differ are underlined. "}
        <button type="button" className="link-btn" onClick={onOpen}>
          Open the source
        </button>
      </p>
      {diff && range && section && onUseWords && c.reason === "quote_not_found" && (
        <p className="use-words">
          <button type="button" className="btn btn-sm" onClick={() => onUseWords(section.text.slice(range[0], range[1]))}>
            Use the source’s words
          </button>
          <span className="legend">The check on save decides the mark.</span>
        </p>
      )}
    </div>
  );
}

interface Props {
  draft: Draft;
  runId: string;
  flagId: string | null;
  /** Items passed over without a decision, shown hatched. */
  skipped: ReadonlySet<string>;
  where: (blockId: string | null) => string | null;
  onMove: (flagId: string) => void;
  onResolve: (flagId: string, note: string | null) => void;
  onReopen: (flagId: string) => void;
  onSkip: (flagId: string) => void;
  onEdit: (blockId: string) => void;
  onOpenSource: (blockId: string, index: number) => void;
  onShowStep: (blockId: string) => void;
  onFinalize: () => void;
  onClose: () => void;
  onUseWords?: (blockId: string, index: number, words: string) => void;
  /** Help looking for a source, for a part with no authority. */
  assist?: (blockId: string) => ReactNode;
}

export function Decide({ draft, runId, flagId, skipped, where, onMove, onResolve, onReopen, onSkip, onEdit, onOpenSource, onShowStep, onFinalize, onClose, onUseWords, assist }: Props) {
  const order = itemOrder(draft);
  const at = order.findIndex((f) => f.flag_id === flagId);
  const flag = at >= 0 ? order[at] : null;
  const open = order.filter((f) => !f.resolved).length;
  const decided = order.length - open;
  const group = flag ? FLAG_GROUPS.find((g) => g.type === flag.type) : undefined;
  const block = flag?.block_id ? allBlocks(draft).find((b) => b.block_id === flag.block_id) : undefined;
  const source = flag ? citationFor(flag, block) : -1;
  const [note, setNote] = useState("");
  const title = useRef<HTMLHeadingElement>(null);
  const ids = useId();
  const allDone = open === 0;

  useEffect(() => {
    setNote(flag?.resolution_note ?? "");
    title.current?.focus({ preventScroll: true });
    // Only when the item changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [flagId, allDone]);

  // R resolves, E edits the step, J and K move to the next and previous item.
  const keys = useRef({ flag, note, at, order, block });
  keys.current = { flag, note, at, order, block };
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      if (e.defaultPrevented || e.metaKey || e.ctrlKey || e.altKey) return;
      if (t && (t.tagName === "TEXTAREA" || t.tagName === "INPUT" || t.isContentEditable || t.closest(".menu, [role='menu']"))) return;
      const { flag: f, note: n, at: i, order: list, block: b } = keys.current;
      const key = e.key.toLowerCase();
      if (key === "j" && i >= 0 && i < list.length - 1) onMove(list[i + 1].flag_id);
      else if (key === "k" && i > 0) onMove(list[i - 1].flag_id);
      else if (key === "r" && f && !f.resolved) onResolve(f.flag_id, n.trim() || null);
      else if (key === "e" && b) onEdit(b.block_id);
      else return;
      e.preventDefault();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onMove, onResolve, onEdit]);

  const text = flag ? flagWords(flag.text) : "";
  const who = text.match(/^(.*?)\s*Who can answer:\s*(.*)$/s);
  const at1 = flag ? where(flag.block_id) : null;

  return (
    <section className="decide-view" aria-labelledby={`${ids}-h`}>
      <div className="items-top">
        <h2 className="lt-title" id={`${ids}-h`}>
          Decide
          {flag && (
            <span className="of num">
              {at + 1} of {order.length}
            </span>
          )}
        </h2>
        <div className="pager">
          <button type="button" className="btn btn-sm btn-icon" aria-label="Previous item" disabled={!flag || at === 0} onClick={() => onMove(order[at - 1].flag_id)}>
            <Icon name="back" />
          </button>
          <button type="button" className="btn btn-sm btn-icon" aria-label="Next item" disabled={!flag || at === order.length - 1} onClick={() => onMove(order[at + 1].flag_id)}>
            <Icon name="next" />
          </button>
          <button type="button" className="btn btn-sm btn-quiet btn-icon" aria-label="Stop deciding" onClick={onClose}>
            <Icon name="close" />
          </button>
        </div>
      </div>
      <div className="prog" role="group" aria-label="Items">
        {order.map((f, i) => (
          <button
            key={f.flag_id}
            type="button"
            className={`${f.resolved ? "is-res" : skipped.has(f.flag_id) ? "is-skip" : ""}${f.flag_id === flagId ? " is-cur" : ""}`}
            aria-label={`Item ${i + 1}, ${ITEM_NAMES[f.type]}, ${f.resolved ? "resolved" : skipped.has(f.flag_id) ? "skipped" : "open"}`}
            aria-current={f.flag_id === flagId}
            onClick={() => onMove(f.flag_id)}
          />
        ))}
      </div>
      <p className="prog-key num">
        <span>{decided} decided</span>
        <span>{open} open</span>
      </p>
      {!flag ? (
        <div className="panel item">
          <h3 className="item-type" ref={title} tabIndex={-1}>
            <span className="ig is-done">
              <Icon name="check" />
            </span>
            Every item has a decision
          </h3>
          <p className="item-text">Read the draft through once more, then finalize it.</p>
          <div className="decide-row">
            <button type="button" className="btn btn-primary" onClick={onFinalize}>
              Finalize…
            </button>
            <button type="button" className="btn btn-quiet" onClick={onClose}>
              Close
            </button>
          </div>
        </div>
      ) : (
        <div className="panel item" key={flag.flag_id}>
          <div className="item-body" data-trace-box="item">
          <h3 className={`item-type${flag.type === "citation_not_verified" ? " t-miss" : ""}`} ref={title} tabIndex={-1}>
            <span className="ig">
              <Icon name={FLAG_ICONS[flag.type]} />
            </span>
            {ITEM_NAMES[flag.type]}
            <span className="item-grp">{group?.first ? "Check first" : group?.title}</span>
          </h3>
          {flag.block_id && at1 ? (
            <button type="button" className="item-step" data-trace-to="" onClick={() => onShowStep(flag.block_id!)}>
              <Icon name="section" />
              {at1}
            </button>
          ) : (
            <span className="item-step is-whole">
              <Icon name="section" />
              Whole draft
            </span>
          )}
          <p className="item-text">{who ? who[1] : text}</p>
          {who && (
            <p className="who">
              Who can answer: <b>{who[2].replace(/\.$/, "")}</b>
            </p>
          )}
          <p className="item-by">{flag.raised_by === "code" ? "Raised by the citation check." : group?.hint}</p>
          {flag.type === "citation_not_verified" && block && source >= 0 && block.citations[source].reason !== null && (
            <Compare
              block={block}
              index={source}
              runId={runId}
              onOpen={() => onOpenSource(block.block_id, source)}
              onUseWords={onUseWords ? (words) => onUseWords(block.block_id, source, words) : undefined}
            />
          )}
          {flag.type === "citation_not_verified" && block && source >= 0 && block.citations[source].reason === null && (
            <p className="item-src">The quote was changed and is being checked. Its mark follows the check.</p>
          )}
          {flag.type === "missing_reference" && block && !flag.resolved && assist?.(block.block_id)}
          {flag.type !== "citation_not_verified" && block && source >= 0 && (
            <p className="item-src">
              <button type="button" className="link-btn" onClick={() => onOpenSource(block.block_id, source)}>
                Open the source: {chipLabel(block.citations[source])}
              </button>
            </p>
          )}
          {flag.resolved && (
            <p className="resolved-note">
              <b>Resolved.</b> {flag.resolution_note ? `Note: ${flag.resolution_note}` : "No note."}
            </p>
          )}
          </div>
          {flag.resolved ? (
            <>
              <div className="decide-row">
                <button type="button" className="btn btn-sm" onClick={() => onReopen(flag.flag_id)}>
                  Reopen
                </button>
                <span className="sp" />
                {open > 0 && (
                  <button type="button" className="btn btn-sm btn-primary" onClick={() => onMove((order.slice(at + 1).find((f) => !f.resolved) ?? order.find((f) => !f.resolved))!.flag_id)}>
                    Next open item
                  </button>
                )}
              </div>
            </>
          ) : (
            <div className="decide">
              {decided === 0 && <p className="explain">Resolving records your decision, with your note. It does not change the step: to change its words, edit it.</p>}
              <label htmlFor={`${ids}-note`}>
                Your note <span className="muted">(optional, kept with the draft)</span>
              </label>
              <textarea
                id={`${ids}-note`}
                value={note}
                placeholder={NOTE_HINTS[flag.type]}
                rows={2}
                onChange={(e) => setNote(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
                    e.preventDefault();
                    onResolve(flag.flag_id, note.trim() || null);
                  }
                  if (e.key === "Escape") {
                    e.preventDefault();
                    e.stopPropagation();
                    title.current?.focus();
                  }
                }}
              />
              <div className="decide-row">
                <button type="button" className="btn btn-primary" onClick={() => onResolve(flag.flag_id, note.trim() || null)}>
                  Mark resolved
                </button>
                {block && at1 && (
                  <button type="button" className="btn" onClick={() => onEdit(block.block_id)}>
                    Edit {at1.toLowerCase()}
                  </button>
                )}
                <span className="sp" />
                <button type="button" className="btn btn-quiet" disabled={at === order.length - 1 && open <= 1} onClick={() => onSkip(flag.flag_id)}>
                  Skip
                </button>
              </div>
              <p className="keys" aria-hidden="true">
                <span>
                  <kbd>R</kbd>resolve
                </span>
                {block && (
                  <span>
                    <kbd>E</kbd>edit
                  </span>
                )}
                <span>
                  <kbd>J</kbd>
                  <kbd>K</kbd>next, previous
                </span>
              </p>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
