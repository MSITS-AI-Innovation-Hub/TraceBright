// Help on an open item: look through the library for a stored source that could support the part. Honest
// progress while it looks (it takes 10 to 20 seconds), then up to three suggestions, each with its quoted
// words lit in the source text. Adding one saves through the normal draft save; the server's check decides
// its mark. No suggestion is a normal answer.
import type { AssistAnswer, Suggestion } from "../../api/types";
import { modelLabel } from "../../api/messages";
import { Icon } from "../../components/Icon";
import { chipLabel } from "../../lib/draft";
import { duration } from "../../lib/format";
import { findQuote } from "../../lib/quote";
import { useSection } from "../../lib/sections";
import { useNow } from "./Live";
import { StatusMark } from "./Strips";

export type AssistState = { phase: "looking"; since: number } | { phase: "done"; answer: AssistAnswer } | { phase: "error"; message: string };

const CONTEXT = 160;

function Excerpt({ s, runId }: { s: Suggestion; runId: string }) {
  const section = useSection(s.citation.section_ref, runId);
  const at = section ? findQuote(section.text, s.citation.quote) : null;
  if (!section || !at) {
    return (
      <p className="sug-text">
        <mark className="lit">{s.citation.quote}</mark>
      </p>
    );
  }
  const from = Math.max(0, section.text.lastIndexOf(" ", Math.max(0, at[0] - CONTEXT)));
  const to = Math.min(section.text.length, section.text.indexOf(" ", Math.min(section.text.length - 1, at[1] + CONTEXT)) + 1 || section.text.length);
  return (
    <p className="sug-text">
      {from > 0 && "…"}
      {section.text.slice(from, at[0]).replace(/\s+/g, " ")}
      <mark className="lit">{section.text.slice(at[0], at[1])}</mark>
      {section.text.slice(at[1], to).replace(/\s+/g, " ")}
      {to < section.text.length && "…"}
    </p>
  );
}

function Looking({ since }: { since: number }) {
  const now = useNow(1000);
  return (
    <p className="assist-looking" role="status">
      <span className="live-dot" aria-hidden="true" />
      Looking through the library for a source… <span className="num">{duration((now - since) / 1000)}</span>
      <span className="muted"> This takes about 10 to 20 seconds.</span>
    </p>
  );
}

interface Props {
  state: AssistState | undefined;
  runId: string;
  /** Sources this part already cites, by ref and quote: their suggestion reads Added. */
  added: ReadonlySet<string>;
  onLook: () => void;
  onAdd: (s: Suggestion) => void;
  onOpen: (s: Suggestion) => void;
}

export function AssistPanel({ state, runId, added, onLook, onAdd, onOpen }: Props) {
  if (!state) {
    return (
      <div className="assist">
        <button type="button" className="btn btn-sm" onClick={onLook}>
          <Icon name="find" />
          Look for a source
        </button>
        <span className="muted">TraceBright looks through the stored library. Staff still decide.</span>
      </div>
    );
  }
  if (state.phase === "looking") return <div className="assist">{<Looking since={state.since} />}</div>;
  if (state.phase === "error") {
    return (
      <div className="assist">
        <p className="assist-none">{state.message}</p>
        <button type="button" className="btn btn-sm" onClick={onLook}>
          Look again
        </button>
      </div>
    );
  }
  const { answer } = state;
  return (
    <section className="assist is-done" aria-label="Sources that could support this part">
      <p className="assist-read muted num">
        Read {answer.sections_read} {answer.sections_read === 1 ? "section" : "sections"} of the library
        {answer.model ? `, with ${modelLabel(answer.model)}` : ""}.
      </p>
      {answer.suggestions.length === 0 ? (
        <p className="assist-none">{answer.notice ?? "No stored source supports this step. It stays marked for staff."}</p>
      ) : (
        <ol className="sugs">
          {answer.suggestions.map((s) => {
            const key = `${s.citation.section_ref}\u0000${s.citation.quote}`;
            const isAdded = added.has(key);
            return (
              <li key={key} className="sug">
                <p className="sug-head">
                  <b>{chipLabel(s.citation)}</b>
                  <StatusMark status={s.status} />
                </p>
                <p className="sug-heading">{s.heading}</p>
                <Excerpt s={s} runId={runId} />
                <p className="sug-why">{s.why}</p>
                <p className="sug-row">
                  <button type="button" className="btn btn-sm" disabled={isAdded} onClick={() => onAdd(s)}>
                    {isAdded ? "Added" : "Add this source"}
                  </button>
                  <button type="button" className="link-btn" onClick={() => onOpen(s)}>
                    Open the source
                  </button>
                </p>
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}
