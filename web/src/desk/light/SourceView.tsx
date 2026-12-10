// A section of a source on the light table: its stored text with every quote the draft takes from it
// lit, the selected one glowing, and when a quote was not found, the draft's words above the closest
// words in the section with the differences underlined.
import { useLayoutEffect, useRef, type ReactNode } from "react";
import type { Block, Citation, Section } from "../../api/types";
import { citationMessage, shortDate, STATUS_NAMES } from "../../api/messages";
import { Icon } from "../../components/Icon";
import { href } from "../../lib/router";
import { closestWords, diffWords, type Diffed } from "../../lib/compare";
import { chipLabel } from "../../lib/draft";
import { missingNumbers } from "../../lib/numbers";
import { findQuote } from "../../lib/quote";
import { useSection } from "../../lib/sections";
import { siteName } from "../../lib/sites";

export { siteName };
import { tickWord } from "../Block";
import { STATUS_WORDS } from "./Strips";

/** "2013 edition" for an older edition whose note names the year. */
export function statusLabel(section: Pick<Section, "status" | "status_note">): string {
  if (section.status === "old_edition") {
    const year = section.status_note.match(/\b(19|20)\d{2}\b/);
    return year ? `${year[0]} edition` : STATUS_WORDS.old_edition;
  }
  return STATUS_WORDS[section.status];
}

function whereFrom(section: Section): string {
  if (section.origin === "web_found") return "Found on the web";
  if (section.status === "synthetic") return "Made for the prototype";
  return siteName(section.url) ?? (section.jurisdiction === "mdrs" ? "MDRS document" : "TraceBright library");
}

export interface Use {
  blockId: string;
  index: number;
  citation: Citation;
  /** "Step 7.6", "Section 3". */
  where: string;
}

interface Range {
  start: number;
  end: number;
  kind: "lit" | "sel" | "near";
}

const words = (list: Diffed[]) =>
  list.map((w, i) => (
    <span key={i}>
      {i > 0 && " "}
      {w.same ? w.word : <span className="d">{w.word}</span>}
    </span>
  ));

function lines(text: string, key: string): ReactNode[] {
  return text.split(/\n+/).flatMap((part, i) => (i === 0 ? [part] : [<span key={`${key}-${i}`} className="nl" />, part]));
}

function SectionText({ section, uses, focus, onUseWords }: { section: Section; uses: Use[]; focus: Citation | null; onUseWords?: (words: string) => void }) {
  const box = useRef<HTMLDivElement>(null);
  const text = section.text;
  const ranges: Range[] = [];
  for (const u of uses) {
    if (u.citation.check !== "verified") continue;
    const at = findQuote(text, u.citation.quote);
    if (at) ranges.push({ start: at[0], end: at[1], kind: focus && u.citation.quote === focus.quote ? "sel" : "lit" });
  }
  let compare: ReactNode = null;
  let nearAt = -1;
  let nearWords: Diffed[] = [];
  if (focus && focus.check !== "verified") {
    const exact = findQuote(text, focus.quote);
    const near = exact ?? closestWords(text, focus.quote);
    if (near) {
      const diff = diffWords(focus.quote, text.slice(near[0], near[1]));
      nearWords = diff.b;
      nearAt = near[0];
      ranges.push({ start: near[0], end: near[1], kind: "near" });
      compare = (
        <span className="icmp" data-trace-to={undefined}>
          <span className="icmp-h">
            <Icon name="miss" />
            The draft quoted
          </span>
          <span className="icmp-q">“{words(diff.a)}”</span>
          <span className="icmp-f">The closest words in this section are outlined below. Words that differ are underlined.</span>
          {onUseWords && (
            <span className="use-words">
              <button type="button" className="btn btn-sm" onClick={() => onUseWords(text.slice(near[0], near[1]))}>
                Use the source’s words
              </button>
              <span className="icmp-f">Replaces the quote with the outlined words. The check on save decides the mark.</span>
            </span>
          )}
        </span>
      );
    } else {
      compare = (
        <span className="icmp" data-trace-to="">
          <span className="icmp-h">
            <Icon name="miss" />
            The draft quoted
          </span>
          <span className="icmp-q">“{focus.quote}”</span>
          <span className="icmp-f">No passage in this section is close to these words.</span>
        </span>
      );
    }
  }

  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const target = el.querySelector<HTMLElement>(".icmp") ?? el.querySelector<HTMLElement>("mark.is-sel");
    if (!target) {
      el.scrollTop = 0;
      return;
    }
    const offset = target.getBoundingClientRect().top - el.getBoundingClientRect().top + el.scrollTop;
    el.scrollTop = Math.max(0, offset - (target.classList.contains("icmp") ? 14 : Math.min(el.clientHeight * 0.18, 90)));
  }, [section, focus]);

  // Cut the text at every range edge, and where the comparison goes (the start of the near passage's line).
  const lineStart = nearAt >= 0 ? text.lastIndexOf("\n", nearAt) + 1 : -1;
  const insertAt = nearAt >= 0 ? (nearAt - lineStart > 160 ? nearAt : lineStart) : compare ? 0 : -1;
  const cuts = new Set([0, text.length]);
  for (const r of ranges) {
    cuts.add(r.start);
    cuts.add(r.end);
  }
  if (insertAt >= 0) cuts.add(insertAt);
  const points = Array.from(cuts).sort((a, b) => a - b);
  const out: ReactNode[] = [];
  const firstSel = ranges.find((r) => r.kind === "sel");
  let selSeen = 0;
  const selCount = firstSel ? points.filter((p, i) => i < points.length - 1 && p >= firstSel.start && points[i + 1] <= firstSel.end).length : 0;
  for (let i = 0; i < points.length - 1; i++) {
    const a = points[i];
    const b = points[i + 1];
    if (a === insertAt && compare) out.push(<span key="cmp">{compare}</span>);
    const cover = ranges.filter((r) => r.start <= a && r.end >= b);
    const near = cover.find((r) => r.kind === "near");
    if (near) {
      if (a === near.start) {
        out.push(
          <mark key={`n${a}`} className="q is-near" data-trace-to="">
            {words(nearWords)}
          </mark>,
        );
      }
      continue;
    }
    const piece = lines(text.slice(a, b), `t${a}`);
    if (!cover.length) {
      out.push(<span key={`t${a}`}>{piece}</span>);
      continue;
    }
    const sel = cover.some((r) => r.kind === "sel");
    if (sel) selSeen += 1;
    out.push(
      <mark
        key={`m${a}`}
        className={`q${sel ? " is-sel" : ""}`}
        data-trace-to={sel && selSeen === 1 ? "" : undefined}
        data-trace-last={sel && selSeen === selCount && selCount > 1 ? "" : undefined}
      >
        {piece}
      </mark>,
    );
  }
  if (insertAt === text.length && compare) out.push(<span key="cmp">{compare}</span>);

  return (
    <div className="src-text" ref={box} tabIndex={0} aria-label={`Text of ${section.citation}`} data-trace-box="source">
      {out}
    </div>
  );
}

interface Props {
  sectionRef: string;
  runId: string;
  /** Every citation of this section in the draft. */
  uses: Use[];
  /** The citation selected, if the section was opened from one. */
  focus: Use | null;
  block?: Block | null;
  onGoTo: (blockId: string) => void;
  /** For a quote that was not found: replace it with the section's closest words. */
  onUseWords?: (words: string) => void;
  /** Shown under the verdict once the quote was replaced, with a way back. */
  replaced?: ReactNode;
}

export function SourceView({ sectionRef, runId, uses, focus, block, onGoTo, onUseWords, replaced }: Props) {
  const section = useSection(sectionRef, runId);
  const c = focus?.citation ?? null;
  const verified = c?.check === "verified";
  const pending = Boolean(c && !verified && c.reason === null);
  const whereLower = focus?.where.toLowerCase() ?? "this step";
  const blocksUsing = Array.from(new Map(uses.map((u) => [u.blockId, u.where])).entries());
  const notInForce = section && section.status !== "in_force";
  let reason = c ? citationMessage(c.reason) : "";
  if (c?.reason === "number_not_in_quote" && block) {
    const missing = missingNumbers(block.text, block.citations.map((x) => x.quote));
    if (missing.length) reason = `The step says "${missing.join(", ")}", but the quoted source text does not.`;
  }

  return (
    <article className="panel src-card" aria-labelledby="src-title">
      <header className="src-head">
        <p className="src-cite">{c ? chipLabel(c) : (section?.citation ?? sectionRef.split("#")[1])}</p>
        <h2 className="src-title" id="src-title" tabIndex={-1}>
          {section === undefined ? <span className="skel skel-title" aria-label="Loading the source" /> : section ? section.heading : (c?.label ?? "Section not found")}
        </h2>
        {section && (
          <p className="badges">
            <span className={`badge st-${section.status}`}>
              <Icon name={section.status} />
              {statusLabel(section)}
            </span>
            <span>
              {whereFrom(section)}, retrieved {shortDate(section.retrieved)}
            </span>
            {section.status !== "synthetic" && /^https?:/.test(section.url) && (
              <a href={section.url} target="_blank" rel="noreferrer">
                <Icon name="external" />
                {section.status === "in_force" ? "Official page" : "Source page"}
                <span className="visually-hidden"> (opens in a new tab)</span>
              </a>
            )}
            {section.origin !== "web_found" && (
              <a className="src-lib" href={href({ page: "library", source: section.source_id, section: section.section_id })}>
                Open in Source library
              </a>
            )}
          </p>
        )}
        {section?.status_note && <p className="status-note">{section.status_note}</p>}
        {section?.status === "synthetic" && !section.status_note && <p className="status-note">A made-up example for the prototype. It has no official page.</p>}
        {c && pending && (
          <div className="verdict is-pending">
            <span className="vg" aria-hidden="true">
              <Icon name="dot" />
            </span>
            <h3>Being checked</h3>
            <p>Staff changed this quote. It is checked against the stored text when the draft saves; its mark follows.</p>
          </div>
        )}
        {c && !pending && (
          <div className={`verdict${verified ? "" : " is-miss"}`}>
            <span className="vg" aria-hidden="true">
              <Icon name={verified ? "check" : "miss"} />
            </span>
            <h3>{verified ? "Found word for word" : tickWord(c.reason) === "not found" ? "Not found in this section" : "Needs review"}</h3>
            <p>
              {verified ? (
                <>
                  The quoted words are in this section. Whether they support {whereLower}
                  {notInForce ? `, and whether a source marked “${STATUS_NAMES[section!.status].toLowerCase()}” can be relied on,` : ""} is for you to judge.
                </>
              ) : (
                reason
              )}
            </p>
          </div>
        )}
        {replaced}
      </header>
      {section === undefined && (
        <div className="src-text is-loading" aria-busy="true" aria-label="Loading the source">
          {[92, 100, 96, 88, 100, 70, 94, 100, 60].map((w, i) => (
            <span key={i} className="skel" style={{ width: `${w}%` }} />
          ))}
        </div>
      )}
      {section === null && (
        <div className="src-text">
          {c && (
            <span className="icmp" data-trace-to="">
              <span className="icmp-h">The draft quoted</span>
              <span className="icmp-q">“{c.quote}”</span>
            </span>
          )}
          <p className="muted">This section is not in the TraceBright library.</p>
        </div>
      )}
      {section && (
        <>
          {blocksUsing.length > 0 && (
            <p className="used-by">
              <span>Cited by</span>
              {blocksUsing.map(([id, where]) => (
                <button key={id} type="button" className="link-btn" onClick={() => onGoTo(id)}>
                  {where}
                </button>
              ))}
            </p>
          )}
          <SectionText section={section} uses={uses} focus={pending ? null : c} onUseWords={c && !verified && c.reason === "quote_not_found" ? onUseWords : undefined} />
        </>
      )}
    </article>
  );
}

interface StepProps {
  /** For a quote not found, replace it with the source's words; and the way back once replaced. */
  onUseWords?: (index: number, words: string) => void;
  replacedNote?: (index: number) => ReactNode;
  /** Under the sources: help looking for another (an open item says a named law is not cited). */
  extra?: ReactNode;
  block: Block;
  label: string;
  index: number;
  runId: string;
  uses: (ref: string) => Use[];
  qualifiers: ReadonlyMap<string, string>;
  onPick: (index: number) => void;
  onGoTo: (blockId: string) => void;
  /** What to show for a part with no citations. */
  empty: ReactNode;
}

/** A selected step: every source it cites with its status, and the one picked, open below. */
export function StepView({ block, label, index, runId, uses, qualifiers, onPick, onGoTo, empty, onUseWords, replacedNote, extra }: StepProps) {
  const cites = block.citations;
  const ok = cites.filter((c) => c.check === "verified").length;
  const at = Math.min(Math.max(index, 0), cites.length - 1);
  const list = useRef<HTMLOListElement>(null);
  useLayoutEffect(() => {
    list.current?.querySelector<HTMLElement>("[aria-current='true']")?.scrollIntoView?.({ block: "nearest" });
  }, [at]);
  if (cites.length === 0) return <>{empty}</>;
  const focus = cites[at];
  return (
    <>
      {cites.length > 1 && (
        <ol className={`panel cites${cites.length > 6 ? " is-long" : ""}`} ref={list} aria-label={`Sources of ${label.toLowerCase()}`}>
          {cites.map((c, i) => {
            const good = c.check === "verified";
            const q = qualifiers.get(c.section_ref);
            return (
              <li key={i}>
                <button type="button" className={`cite-row${i === at ? " is-on" : ""}`} aria-current={i === at} onClick={() => onPick(i)}>
                  <span className={`cite-g${good ? "" : " is-miss"}`} aria-hidden="true">
                    <Icon name={good ? "check" : "miss"} />
                  </span>
                  <span className="cite-l">{chipLabel(c)}</span>
                  <span className={`cite-s${good ? "" : " is-miss"}`}>{good ? (q ?? "") : tickWord(c.reason)}</span>
                </button>
              </li>
            );
          })}
        </ol>
      )}
      <SourceView
        key={`${focus.section_ref}-${at}`}
        sectionRef={focus.section_ref}
        runId={runId}
        uses={uses(focus.section_ref)}
        focus={{ blockId: block.block_id, index: at, citation: focus, where: label }}
        block={block}
        onGoTo={onGoTo}
        onUseWords={onUseWords ? (words) => onUseWords(at, words) : undefined}
        replaced={replacedNote?.(at)}
      />
      {extra}
      <p className="hint-line">
        {ok} of {cites.length} {cites.length === 1 ? "quote" : "quotes"} found word for word.
      </p>
    </>
  );
}
