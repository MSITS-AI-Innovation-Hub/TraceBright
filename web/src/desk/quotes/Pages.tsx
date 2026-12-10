// What opens over the quotes column: a citation's source with its words lit, an open item to decide, what a part
// rests on (MDRS practice, a staff edit, no authority), or a source section. Labels, not sentences. The buttons of a
// page are at its foot; the procedure column beside it never moves.
import { useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import type { Block, Citation, Flag, Lesson, Section } from "../../api/types";
import { flagWords, shortDate } from "../../api/messages";
import { Icon } from "../../components/Icon";
import { closestWords, diffWords, type Diffed } from "../../lib/compare";
import { chipLabel } from "../../lib/draft";
import { missingNumbers } from "../../lib/numbers";
import { findQuote } from "../../lib/quote";
import { href } from "../../lib/router";
import { useSection } from "../../lib/sections";
import { siteName } from "../../lib/sites";
import { withBlanks } from "../Block";
import { ITEM_NAMES } from "../light/Decide";
import { Change } from "../light/Practice";
import { statusLabel } from "../light/SourceView";
import { Chip, citeState, reasonLabel, StatusTag, Tag } from "./marks";

function whereFrom(section: Section): string {
  if (section.origin === "web_found") return "Found on the web";
  if (section.status === "synthetic") return "Made for the prototype";
  return siteName(section.url) ?? (section.jurisdiction === "mdrs" ? "MDRS document" : "TraceBright library");
}

export function PageTop({ title, children, onClose }: { title: string; children?: ReactNode; onClose: () => void }) {
  return (
    <div className="sp-top">
      <h2 className="sp-title" tabIndex={-1}>
        {title}
      </h2>
      <span className="gap" />
      {children}
      <button type="button" className="btn btn-sm btn-icon" aria-label="Close" title="Close (Esc)" onClick={onClose}>
        <Icon name="close" />
      </button>
    </div>
  );
}

const underlined = (list: Diffed[]) =>
  list.map((w, i) => (
    <span key={i}>
      {i > 0 && " "}
      {w.same ? w.word : <u>{w.word}</u>}
    </span>
  ));

function pieces(text: string, key: string): ReactNode[] {
  return text.split(/\n+/).flatMap((part, i) => (i === 0 ? [part] : [<span key={`${key}-${i}`} className="nl" />, part]));
}

/** A section's stored words, with the quoted words lit: yellow when found, the light red tint with the differing words underlined
 * when they need review. The lit words are brought into view inside the box; nothing else moves. */
export function SectionWords({ section, quote, state }: { section: Section; quote: string | null; state: "found" | "review" | "pending" }) {
  const box = useRef<HTMLDivElement>(null);
  const text = section.text;
  let range = quote ? findQuote(text, quote) : null;
  let near: Diffed[] | null = null;
  if (!range && quote && state === "review") {
    range = closestWords(text, quote);
    if (range) near = diffWords(quote, text.slice(range[0], range[1])).b;
  }
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const mark = el.querySelector<HTMLElement>("mark");
    el.scrollTop = mark ? Math.max(0, mark.offsetTop - el.offsetTop - Math.min(60, el.clientHeight * 0.25)) : 0;
  }, [section, quote]);
  const out: ReactNode[] = [];
  if (!range) out.push(...pieces(text, "all"));
  else {
    out.push(...pieces(text.slice(0, range[0]), "a"));
    out.push(
      <mark key="m" className={state === "found" ? "lit" : "near"} data-lit="">
        {near ? underlined(near) : pieces(text.slice(range[0], range[1]), "m")}
      </mark>,
    );
    out.push(...pieces(text.slice(range[1]), "b"));
  }
  return (
    <div className="qb-src-text" ref={box} tabIndex={0} aria-label={`${section.citation}, the source’s words`}>
      {out}
    </div>
  );
}

function SourceHead({ section }: { section: Section }) {
  return (
    <div className="src-h">
      <b>
        {section.citation}
        <span>{section.heading}</span>
      </b>
      <StatusTag status={section.status} words={statusLabel(section)} />
      <span>
        {whereFrom(section)}, {shortDate(section.retrieved)}
      </span>
      {section.status !== "synthetic" && /^https?:/.test(section.url) && (
        <a className="link-btn with-icon" href={section.url} target="_blank" rel="noreferrer">
          {section.status === "in_force" ? "Official page" : "Source page"}
          <Icon name="external" />
          <span className="visually-hidden"> (opens in a new tab)</span>
        </a>
      )}
      {section.origin !== "web_found" && (
        <a className="link-btn src-lib" href={href({ page: "library", source: section.source_id, section: section.section_id })}>
          Open in Source library
        </a>
      )}
    </div>
  );
}

function Loading() {
  return (
    <div className="qb-src-text is-loading" aria-busy="true" aria-label="Loading the source">
      {[92, 100, 96, 88, 100, 70, 94].map((w, i) => (
        <span key={i} className="skel" style={{ width: `${w}%` }} />
      ))}
    </div>
  );
}

interface CiteProps {
  block: Block;
  index: number;
  where: string;
  nums: number[];
  qualifiers: ReadonlyMap<string, string>;
  daggers: ReadonlyMap<string, string>;
  runId: string;
  /** Other parts citing the same passage. */
  alsoCited: { blockId: string; where: string }[];
  openFlag: Flag | null;
  finalized: boolean;
  /** The quote was replaced with the source's words here; the earlier one can be put back. */
  replaced: boolean;
  assist?: ReactNode;
  onPick: (index: number) => void;
  onClose: () => void;
  onDecide: (flagId: string) => void;
  onEdit: () => void;
  onUseWords: (words: string) => void;
  onUndoWords: () => void;
  onGoTo: (blockId: string) => void;
}

/** A citation's source, opened over the quotes column. */
export function CitePage(p: CiteProps) {
  const cites = p.block.citations;
  const at = Math.min(Math.max(p.index, 0), cites.length - 1);
  const c: Citation = cites[at];
  const state = citeState(c);
  const section = useSection(c.section_ref, p.runId);
  const text = section?.text ?? "";
  const exact = section ? findQuote(text, c.quote) : null;
  const near = section && state === "review" && !exact && c.reason === "quote_not_found" ? closestWords(text, c.quote) : null;
  const diff = near ? diffWords(c.quote, text.slice(near[0], near[1])) : null;
  const missing = c.reason === "number_not_in_quote" ? missingNumbers(p.block.text, cites.map((x) => x.quote)) : [];
  return (
    <>
      <PageTop title={p.where} onClose={p.onClose} />
      {cites.length > 1 && (
        <div className="d-tabs" role="group" aria-label={`Citations of ${p.where}`}>
          {cites.map((x, i) => (
            <Chip key={i} n={p.nums[i]} state={citeState(x)} label={chipLabel(x)} qualifier={p.qualifiers.get(x.section_ref)} dagger={p.daggers.get(x.section_ref)} on={i === at} size="md" onClick={() => p.onPick(i)} />
          ))}
          <span className="qb-of num">
            {at + 1} of {cites.length}
          </span>
          <span className="qb-of" aria-hidden="true">
            <kbd>[</kbd> <kbd>]</kbd>
          </span>
        </div>
      )}
      <div className="d-head">
        <Chip n={p.nums[at]} state={state} label={chipLabel(c)} qualifier={p.qualifiers.get(c.section_ref)} dagger={p.daggers.get(c.section_ref)} size="md" />
        <span className="d-label">{chipLabel(c)}</span>
        {state === "found" ? <Tag kind="found">Found word for word</Tag> : state === "review" ? <Tag kind="review">Needs review</Tag> : <Tag kind="pending">Being checked</Tag>}
        {state === "review" && <span className="d-reason">{reasonLabel(c.reason)}</span>}
      </div>
      {p.replaced && !p.finalized && (
        <p className="d-reason">
          Quote replaced with the source’s words.{" "}
          <button type="button" className="link-btn" onClick={p.onUndoWords}>
            Put the earlier quote back
          </button>
        </p>
      )}
      {state === "review" && c.reason === "quote_not_found" && (
        <div className="qb-cmp">
          <span className="qb-cmp-l">Draft quoted</span>
          <q>{diff ? underlined(diff.a) : c.quote}</q>
          <span className="qb-cmp-l">{section === undefined ? "" : diff ? "Closest words in the source, differences underlined" : "No close words in this section"}</span>
        </div>
      )}
      {state === "review" && c.reason === "number_not_in_quote" && missing.length > 0 && (
        <div className="qb-cmp">
          <span className="qb-cmp-l">Part says</span>
          <q>{missing.join(", ")}</q>
        </div>
      )}
      {state === "review" && c.reason !== "quote_not_found" && c.reason !== "number_not_in_quote" && !exact && section !== undefined && (
        <div className="qb-cmp">
          <span className="qb-cmp-l">Draft quoted</span>
          <q>{c.quote}</q>
        </div>
      )}
      {section === undefined && <Loading />}
      {section === null && <p className="d-reason">Section not in the TraceBright library</p>}
      {section && (
        <>
          <SourceHead section={section} />
          <SectionWords section={section} quote={c.quote} state={state} />
        </>
      )}
      {p.alsoCited.length > 0 && (
        <p className="used">
          <span>Also cited by</span>
          {p.alsoCited.map((u) => (
            <button key={u.blockId} type="button" className="link-btn" onClick={() => p.onGoTo(u.blockId)}>
              {u.where}
            </button>
          ))}
        </p>
      )}
      {p.assist}
      {!p.finalized && state === "review" && (
        <div className="sp-foot">
          {p.openFlag && (
            <button type="button" className="btn btn-sm btn-primary" onClick={() => p.onDecide(p.openFlag!.flag_id)}>
              Decide
            </button>
          )}
          {diff && section && near && (
            <button type="button" className="btn btn-sm" onClick={() => p.onUseWords(text.slice(near[0], near[1]))}>
              Use the source’s words
            </button>
          )}
          <button type="button" className="btn btn-sm" onClick={p.onEdit}>
            Edit the part <kbd aria-hidden="true">E</kbd>
          </button>
        </div>
      )}
    </>
  );
}

interface FlagProps {
  flag: Flag;
  /** Where the item is in the list, and how many there are. */
  at: number;
  of: number;
  where: string | null;
  block: Block | undefined;
  finalized: boolean;
  openLeft: number;
  assist?: ReactNode;
  onPrev: () => void;
  onNext: () => void;
  onClose: () => void;
  onResolve: (note: string | null) => void;
  onReopen: () => void;
  onEdit: () => void;
  onOpenSource: () => void;
}

/** An open item: what it is, a note, and the decision. */
export function FlagPage(p: FlagProps) {
  const { flag } = p;
  const [note, setNote] = useState(flag.resolution_note ?? "");
  const ids = useId();
  useEffect(() => setNote(flag.resolution_note ?? ""), [flag.flag_id, flag.resolution_note]);
  const text = flagWords(flag.text);
  const who = text.match(/^(.*?)\s*Who can answer:\s*(.*)$/s);
  const seeSource = p.block && p.block.citations.length > 0 && flag.type !== "missing_reference";
  return (
    <>
      <PageTop title={p.where ?? "Whole draft"} onClose={p.onClose}>
        <span className="pos num">
          {p.at + 1} of {p.of}
        </span>
        <button type="button" className="btn btn-sm btn-icon" aria-label="Previous open item" title="Previous (P)" onClick={p.onPrev}>
          <Icon name="back" />
        </button>
        <button type="button" className="btn btn-sm btn-icon" aria-label="Next open item" title="Next (N)" onClick={p.onNext}>
          <Icon name="next" />
        </button>
      </PageTop>
      <div className="d-head">
        {flag.resolved ? <Tag kind="done">Resolved</Tag> : <Tag kind="flag">To decide</Tag>}
        <span className="d-label">{ITEM_NAMES[flag.type]}</span>
      </div>
      <p className="f-text">{who ? who[1] : text}</p>
      {who && (
        <p className="d-reason">
          Who can answer: <b>{who[2].replace(/\.$/, "")}</b>
        </p>
      )}
      {flag.resolved ? (
        <>
          <dl className="ba">
            <dt>Note</dt>
            <dd>{flag.resolution_note || "None"}</dd>
          </dl>
          {!p.finalized && (
            <div className="f-actions">
              <button type="button" className="btn btn-sm btn-primary" data-focus="" onClick={p.onNext} disabled={p.openLeft === 0}>
                {p.openLeft ? (
                  <>
                    Next open item <kbd aria-hidden="true">N</kbd>
                  </>
                ) : (
                  "All decided"
                )}
              </button>
              <button type="button" className="btn btn-sm" onClick={p.onReopen}>
                Reopen
              </button>
            </div>
          )}
        </>
      ) : p.finalized ? (
        <p className="d-reason">Open at finalizing</p>
      ) : (
        <>
          <label className="visually-hidden" htmlFor={`${ids}-note`}>
            Note, optional, kept with the draft
          </label>
          <textarea
            id={`${ids}-note`}
            className="note"
            rows={2}
            value={note}
            placeholder="Note (optional)"
            onChange={(e) => setNote(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                p.onResolve(note.trim() || null);
              }
            }}
          />
          <div className="f-actions">
            <button type="button" className="btn btn-sm btn-primary" onClick={() => p.onResolve(note.trim() || null)}>
              Mark resolved <kbd aria-hidden="true">R</kbd>
            </button>
            {p.block && (
              <button type="button" className="btn btn-sm" onClick={p.onEdit}>
                Edit the part <kbd aria-hidden="true">E</kbd>
              </button>
            )}
            {seeSource && (
              <button type="button" className="btn btn-sm" onClick={p.onOpenSource}>
                Open source
              </button>
            )}
          </div>
          {p.assist}
        </>
      )}
      <p className="d-reason qb-quiet">{flag.raised_by === "code" ? "From the citation check" : "From the writer"}</p>
    </>
  );
}

interface BasisProps {
  what: "practice" | "edited" | "none";
  block: Block;
  where: string;
  original: string | null;
  lesson: Lesson | null;
  lessonsLoaded: boolean;
  lessonDate: string | null;
  checkedAgain: boolean;
  finalized: boolean;
  openFlag: Flag | null;
  assist?: ReactNode;
  onClose: () => void;
  onRestore: () => void;
  onEdit: () => void;
  onDecide: (flagId: string) => void;
}

/** What a part rests on when it is not a found quote: MDRS practice, a staff edit, or nothing found yet. */
export function BasisPage(p: BasisProps) {
  return (
    <>
      <PageTop title={p.where} onClose={p.onClose} />
      {p.what === "practice" ? (
        <>
          <div className="d-head">
            <Tag kind="practice">MDRS practice</Tag>
            <span className="d-reason">Staff edit{p.lessonDate ? `, ${shortDate(p.lessonDate)}` : ""}</span>
          </div>
          {!p.lessonsLoaded ? (
            <span className="skel" aria-label="Loading the lesson" />
          ) : p.lesson ? (
            <>
              <Change before={p.lesson.before} after={p.lesson.after} />
              {p.lesson.staff_note && (
                <dl className="ba">
                  <dt>Note</dt>
                  <dd>{p.lesson.staff_note}</dd>
                </dl>
              )}
            </>
          ) : (
            <p className="d-reason">Lesson removed since; the words stay MDRS practice</p>
          )}
          <p className="used">
            <span>Practice, not law</span>
            <a className="link-btn" href={href({ page: "lessons" })}>
              Lessons
            </a>
          </p>
        </>
      ) : p.what === "edited" ? (
        <>
          <div className="d-head">
            <Tag kind="edited">Edited by staff</Tag>
            {p.block.citations.length > 0 && <span className="d-reason">{p.checkedAgain ? "Quotes re-checked" : "Quotes not yet re-checked"}</span>}
          </div>
          <dl className="ba">
            <dt>Before</dt>
            <dd>{p.original ? withBlanks(p.original) : "A new part"}</dd>
            <dt>Now</dt>
            <dd>{p.block.text ? withBlanks(p.block.text) : "Empty"}</dd>
          </dl>
          {!p.finalized && (
            <div className="f-actions">
              {p.original !== null && (
                <button type="button" className="btn btn-sm" onClick={p.onRestore}>
                  Put back TraceBright’s words
                </button>
              )}
              <button type="button" className="btn btn-sm" onClick={p.onEdit}>
                Edit <kbd aria-hidden="true">E</kbd>
              </button>
            </div>
          )}
        </>
      ) : (
        <>
          <div className="d-head">
            {p.block.basis === "none_identified" ? <Tag kind="none">No authority identified</Tag> : <Tag kind="flag">To decide</Tag>}
            {p.openFlag && <span className="d-reason">{ITEM_NAMES[p.openFlag.type]}</span>}
          </div>
          {p.assist}
          {!p.finalized && (
            <div className="f-actions">
              {p.openFlag && (
                <button type="button" className="btn btn-sm btn-primary" onClick={() => p.onDecide(p.openFlag!.flag_id)}>
                  Decide
                </button>
              )}
              <button type="button" className="btn btn-sm" onClick={p.onEdit}>
                Edit the part <kbd aria-hidden="true">E</kbd>
              </button>
            </div>
          )}
        </>
      )}
    </>
  );
}

/** A source section opened on its own (from a suggestion or the list of sources), its quoted words lit. */
export function SectionPage({ sectionRef, quote, runId, onClose }: { sectionRef: string; quote: string | null; runId: string; onClose: () => void }) {
  const section = useSection(sectionRef, runId);
  return (
    <>
      <PageTop title={section?.citation ?? sectionRef.split("#")[1] ?? "Source"} onClose={onClose} />
      {section === undefined && <Loading />}
      {section === null && <p className="d-reason">Section not in the TraceBright library</p>}
      {section && (
        <>
          <SourceHead section={section} />
          <SectionWords section={section} quote={quote} state="found" />
        </>
      )}
    </>
  );
}
