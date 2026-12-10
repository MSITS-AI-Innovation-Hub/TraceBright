// The agency's procedures by division, on their own page: each a name, where it stands, and its buttons. A procedure
// with a finalized current version keeps it on its row, with Open; beside it a newer draft not yet finalized, with its
// own Open, or else Draft new version. Without one, Open for its latest draft or Draft to start one, in the mode chosen
// at the top of the page. A quiet History opens every draft made for it.
import { useRef, useState, type ReactNode } from "react";
import type { Procedure, Procedures } from "../api/types";
import { Icon } from "../components/Icon";
import { href } from "../lib/router";
import { DraftTag, standingOf, type Standing } from "./DraftTag";
import { History } from "./History";

function standing(p: Procedure): Standing {
  if (p.current) return "finalized";
  return standingOf(p.run?.state, Boolean(p.run?.finalized));
}

/** "2 of 17 finalized · 1 drafted · 1 drafting" */
export function boardCount(data: Procedures): string {
  const all = data.divisions.flatMap((d) => d.procedures);
  const n = (s: Standing) => all.filter((p) => standing(p) === s).length;
  const parts = [`${n("finalized")} of ${all.length} finalized`];
  if (n("drafted")) parts.push(`${n("drafted")} drafted`);
  if (n("drafting")) parts.push(`${n("drafting")} drafting`);
  return parts.join(" · ");
}

interface Props {
  data: Procedures | null;
  loading: boolean;
  busy: string | null;
  /** Drafts it in the mode chosen at the top of the page: a first draft, or a new version of a finalized one. */
  onStart: (p: Procedure) => void;
  /** What sits at the right of the heading: the mode the one-click Draft uses. */
  tools?: ReactNode;
  /** A version was withdrawn from a history: the board is asked for again. */
  onChanged?: () => void;
}

export function Board({ data, loading, busy, onStart, tools, onChanged }: Props) {
  const [shown, setShown] = useState<string | null>(null);
  const historyButtons = useRef(new Map<string, HTMLButtonElement>());
  const head = (
    <header className="procs-head">
      <h1 id="procs-h">MDRS procedures</h1>
      <span className="procs-count num">{data ? boardCount(data) : ""}</span>
      {tools && <div className="procs-tools">{tools}</div>}
    </header>
  );
  if (loading && !data) {
    return (
      <section className="procs" aria-labelledby="procs-h" aria-busy="true">
        {head}
        {[5, 4, 4].map((n, i) => (
          <div key={i} className="procs-group">
            <span className="skel skel-short" />
            {Array.from({ length: n }, (_, j) => (
              <span key={j} className="skel" />
            ))}
          </div>
        ))}
      </section>
    );
  }
  if (!data) return null;

  const start = (p: Procedure, words: string, label: string) => (
    <button type="button" className="btn btn-sm" onClick={() => onStart(p)} aria-label={label} aria-busy={busy === p.procedure_id || undefined} disabled={busy !== null}>
      {busy === p.procedure_id ? "Starting…" : words}
    </button>
  );
  const open = (runId: string, words: string, label: string) => (
    <a className="btn btn-sm" href={href({ page: "run", runId })} aria-label={label}>
      {words}
    </a>
  );

  return (
    <section className="procs" aria-labelledby="procs-h">
      {head}
      {data.divisions.map((d) => (
        <div key={d.name} className="procs-group">
          <h2 className="procs-div">{d.name}</h2>
          <ul className="procs-list">
            {d.procedures.map((p) => {
              const s = standing(p);
              const { current, draft } = p;
              const latest = current ?? p.run;
              const listId = `history-${p.procedure_id}`;
              const isOpen = shown === p.procedure_id;
              return (
                <li key={p.procedure_id} className={`prow${draft ? " has-newer" : ""}${isOpen ? " is-open" : ""}`}>
                  <div className="prow-line">
                    <span className="prow-n">
                      <span className="prow-name" title={p.name}>
                        {p.name}
                      </span>
                      {p.run && (
                        <button
                          type="button"
                          className="prow-h"
                          aria-expanded={isOpen}
                          aria-controls={isOpen ? listId : undefined}
                          aria-label={`History of ${p.name}`}
                          data-ahead={`history:${p.procedure_id}`}
                          ref={(el) => {
                            if (el) historyButtons.current.set(p.procedure_id, el);
                            else historyButtons.current.delete(p.procedure_id);
                          }}
                          onClick={() => setShown(isOpen ? null : p.procedure_id)}
                        >
                          History
                          <Icon name="chevron" />
                        </button>
                      )}
                    </span>
                    <span className="prow-s">
                      <DraftTag standing={s} open={latest?.open_flags ?? 0} finalizedOn={latest?.finalized ?? (s === "finalized" ? latest?.updated : null)} />
                    </span>
                    <span className="prow-a">
                      {current ? (
                        <>
                          {open(current.run_id, "Open", `Open the current version of ${p.name}`)}
                          {!draft && start(p, "Draft new version", `Draft a new version of ${p.name}`)}
                        </>
                      ) : p.run && s !== "failed" ? (
                        open(p.run.run_id, "Open", `Open the draft of ${p.name}`)
                      ) : (
                        start(p, "Draft", `Draft ${p.name}`)
                      )}
                    </span>
                  </div>
                  {current && draft && (
                    <div className="prow-line is-newer">
                      <span />
                      <span className="prow-s">
                        <DraftTag standing={standingOf(draft.state)} open={draft.open_flags} newer />
                      </span>
                      <span className="prow-a">{open(draft.run_id, "Open draft", `Open the newer draft of ${p.name}`)}</span>
                    </div>
                  )}
                  {isOpen && (
                    <History
                      id={listId}
                      procedure={p}
                      onChanged={onChanged}
                      onClose={() => {
                        setShown(null);
                        historyButtons.current.get(p.procedure_id)?.focus();
                      }}
                    />
                  )}
                </li>
              );
            })}
          </ul>
        </div>
      ))}
    </section>
  );
}
