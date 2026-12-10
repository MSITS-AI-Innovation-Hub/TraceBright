// The library strips: one cell per section of each source, grey when read, lit when a quote was found
// there. During a run they fill as the work happens; afterwards they are the map of where the quotes come
// from, and a lit cell opens its section. A source with hundreds of sections still fits: cells are binned.
import { useLayoutEffect, useRef, useState } from "react";
import type { SourceStatus } from "../../api/types";
import { Icon } from "../../components/Icon";

export interface StripRow {
  id: string;
  title: string;
  status: SourceStatus;
  /** How many cells: the source's sections in the library, or the sections cited (runs saved before progress was kept). */
  count: number;
  read: ReadonlySet<number>;
  /** Positions with a quote found, and the section ref there when known. */
  found: ReadonlyMap<number, string | undefined>;
  /** The section ref of read positions, when known: shown on hover. */
  readRefs?: ReadonlyMap<number, string>;
  /** Right-hand counts, already in words. */
  counts: { read?: number; quoted?: number; quotes?: number; sections?: number; cited?: number };
}

export const STATUS_WORDS: Record<SourceStatus, string> = {
  in_force: "In force",
  proposed: "Proposed",
  repealed: "Repealed",
  old_edition: "Older edition",
  synthetic: "Synthetic example",
  unknown: "Status not confirmed",
};

const MIN_CELL = 4;
const GAP = 2;

function useWidth(fallback: number) {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(fallback);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (el.clientWidth) setWidth(el.clientWidth);
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) => setWidth(Math.round(entry.contentRect.width)));
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  return [ref, width] as const;
}

interface Cell {
  state: "" | "is-read" | "is-found";
  ref?: string;
  /** A read section's ref, for its title. */
  readRef?: string;
  first: number;
  last: number;
}

/** The cells to draw: one per section, or per run of sections when there are more than fit. */
export function binCells(row: Pick<StripRow, "count" | "read" | "found" | "readRefs">, width: number): Cell[] {
  const count = Math.max(0, row.count);
  const fit = Math.max(1, Math.floor((width + GAP) / (MIN_CELL + GAP)));
  const bins = Math.min(count, fit);
  const cells: Cell[] = [];
  for (let b = 0; b < bins; b++) {
    const first = Math.floor((b * count) / bins);
    const last = Math.max(first, Math.floor(((b + 1) * count) / bins) - 1);
    let state: Cell["state"] = "";
    let ref: string | undefined;
    let readRef: string | undefined;
    for (let p = first; p <= last; p++) {
      if (row.found.has(p)) {
        state = "is-found";
        ref = ref ?? row.found.get(p);
      } else if (row.read.has(p)) {
        if (!state) state = "is-read";
        readRef = readRef ?? row.readRefs?.get(p);
      }
    }
    cells.push({ state, ref, readRef, first, last });
  }
  return cells;
}

function Cells({ row, onOpen, onOpenSource, labelOf }: { row: StripRow; onOpen?: (ref: string) => void; onOpenSource?: (sourceId: string) => void; labelOf: (ref: string) => string }) {
  const [box, width] = useWidth(360);
  const cells = binCells(row, width);
  return (
    <div className={`cells${cells.length < row.count ? " is-binned" : ""}`} ref={box}>
      {cells.map((c) => {
        const cls = `cell ${c.state}`;
        if (c.state === "is-found" && c.ref && onOpen) {
          const label = labelOf(c.ref);
          return (
            <button
              key={c.first}
              type="button"
              className={cls}
              data-ref={c.ref}
              title={label}
              aria-label={`${label}: open the source`}
              onClick={() => onOpen(c.ref!)}
            />
          );
        }
        if (c.state === "is-found" && !c.ref && onOpenSource) {
          // The run did not say which section sits here: open the sections the draft cites from this source.
          return (
            <button
              key={c.first}
              type="button"
              className={cls}
              title={`${row.title}: the sections the draft quotes`}
              aria-label={`${row.title}: open the sections the draft quotes`}
              onClick={() => onOpenSource(row.id)}
            />
          );
        }
        const known = c.ref ?? (c.state === "is-read" ? c.readRef : undefined);
        return <span key={c.first} className={cls} data-ref={c.ref} title={known ? labelOf(known) : undefined} />;
      })}
    </div>
  );
}

function Counts({ row }: { row: StripRow }) {
  const { read, quoted, quotes, sections, cited } = row.counts;
  return (
    <span className="lib-ct num">
      {sections !== undefined && <>{sections.toLocaleString("en-US")} {sections === 1 ? "section" : "sections"}</>}
      {read !== undefined && (
        <>
          <b>{read}</b> read{" "}
        </>
      )}
      {cited !== undefined && (
        <>
          <b>{cited}</b> cited{" "}
        </>
      )}
      {quoted !== undefined && (
        <>
          <b>{quoted}</b> quoted
        </>
      )}
      {quotes !== undefined && (
        <>
          <b>{quotes}</b> {quotes === 1 ? "quote" : "quotes"}
        </>
      )}
    </span>
  );
}

export function StatusMark({ status }: { status: SourceStatus }) {
  return (
    <span className={`lib-st st-${status}`}>
      <Icon name={status} />
      {STATUS_WORDS[status]}
    </span>
  );
}

interface Props {
  rows: StripRow[];
  /** Lit cells open their section. */
  onOpen?: (ref: string) => void;
  /** Lit cells whose section is not known open the source's cited sections. */
  onOpenSource?: (sourceId: string) => void;
  labelOf?: (ref: string) => string;
  /** More rows than this fold behind "Show all". */
  fold?: number;
  /** The key under the strips: which cell states can appear. */
  keyFor?: "live" | "cited" | "library";
  label: string;
}

export function Strips({ rows, onOpen, onOpenSource, labelOf = (r) => r, fold = 6, keyFor = "live", label }: Props) {
  const [all, setAll] = useState(false);
  const shown = all || rows.length <= fold + 1 ? rows : rows.slice(0, fold);
  const rest = rows.slice(shown.length);
  return (
    <div className="panel lib" role="group" aria-label={label}>
      {shown.map((row) => (
        <div className="lib-row" key={row.id} data-source={row.id}>
          <p className="lib-top">
            <span className="lib-nm" title={row.title}>
              {row.title}
            </span>
            <StatusMark status={row.status} />
            <Counts row={row} />
          </p>
          <Cells row={row} onOpen={onOpen} onOpenSource={onOpenSource} labelOf={labelOf} />
        </div>
      ))}
      {rest.length > 0 && (
        <button type="button" className="link-btn lib-more" aria-expanded={all} onClick={() => setAll(true)}>
          Show {rest.length} more {rest.length === 1 ? "source" : "sources"}
        </button>
      )}
      {all && rows.length > fold + 1 && (
        <button type="button" className="link-btn lib-more" aria-expanded={all} onClick={() => setAll(false)}>
          Show fewer sources
        </button>
      )}
      <p className="lib-key" aria-hidden="true">
        {keyFor !== "cited" && (
          <span>
            <i />
            Section in the library
          </span>
        )}
        {keyFor === "live" && (
          <span>
            <i className="r" />
            Read
          </span>
        )}
        {keyFor !== "library" && (
          <span>
            <i className="f" />
            Quote found
          </span>
        )}
      </p>
    </div>
  );
}
