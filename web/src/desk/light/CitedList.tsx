// The sections of one source that the draft quotes, each with how often. Opened from the map when the
// run did not record which section each lit cell is.
import type { SourceStatus } from "../../api/types";
import { Icon } from "../../components/Icon";
import { useSection } from "../../lib/sections";
import type { Use } from "./SourceView";
import { StatusMark } from "./Strips";

function Row({ sectionRef, runId, uses, onOpen }: { sectionRef: string; runId: string; uses: Use[]; onOpen: (ref: string) => void }) {
  const section = useSection(sectionRef, runId);
  const quotes = new Set(uses.map((u) => u.citation.quote)).size;
  const where = Array.from(new Set(uses.map((u) => u.where)));
  return (
    <li>
      <button type="button" className="cited-row" onClick={() => onOpen(sectionRef)}>
        <span className="cited-t">{section ? section.citation : (uses[0]?.citation.label ?? sectionRef)}</span>
        <span className="cited-h">{section?.heading ?? ""}</span>
        <span className="cited-c num">
          {quotes} {quotes === 1 ? "quote" : "quotes"}, {where.length === 1 ? where[0].toLowerCase() : `${where.length} parts`}
        </span>
        <Icon name="chevron" />
      </button>
    </li>
  );
}

export function CitedList({ title, status, refs, runId, usesOf, onOpen }: { title: string; status: SourceStatus; refs: string[]; runId: string; usesOf: (ref: string) => Use[]; onOpen: (ref: string) => void }) {
  return (
    <section className="panel src-card cited" aria-labelledby="cited-title">
      <header className="src-head">
        <p className="src-cite">Where the quotes come from</p>
        <h2 className="src-title" id="cited-title" tabIndex={-1}>
          {title}
        </h2>
        <p className="badges">
          <StatusMark status={status} />
        </p>
        <p className="status-note">
          The draft quotes {refs.length === 1 ? "1 section" : `${refs.length} sections`} of this source. Open one to see its quoted words lit.
        </p>
      </header>
      <ul className="cited-list">
        {refs.map((ref) => (
          <Row key={ref} sectionRef={ref} runId={runId} uses={usesOf(ref)} onOpen={onOpen} />
        ))}
      </ul>
    </section>
  );
}
