// Finalize: what stays open and what TraceBright will remember, then the finalized record.
import { useEffect, useRef, useState } from "react";
import type { Draft } from "../../api/types";
import { FLAG_GROUPS, flagTypeName } from "../../api/messages";
import { Icon } from "../../components/Icon";
import { openFlags } from "../../lib/draft";
import type { PendingLesson } from "../../lib/lessons";
import { href } from "../../lib/router";
import { WordButton } from "../WordButton";

/** Long changes are cut at a word, never inside one. */
function clip(text: string, max = 200): string {
  if (text.length <= max) return text;
  const cut = text.slice(0, max);
  const space = cut.lastIndexOf(" ");
  return `${(space > max * 0.6 ? cut.slice(0, space) : cut).trimEnd()}…`;
}

/** "1 citation needs review, 9 open questions" */
export function openItemsSummary(draft: Draft): string {
  const open = openFlags(draft);
  return FLAG_GROUPS.map((g) => {
    const n = open.filter((f) => f.type === g.type).length;
    return n ? `${n} ${flagTypeName(g.type, n)}` : "";
  })
    .filter(Boolean)
    .join(", ");
}

interface Props {
  draft: Draft;
  lessons: PendingLesson[];
  onCancel: () => void;
  onConfirm: () => Promise<void>;
}

export function FinalizeView({ draft, lessons, onCancel, onConfirm }: Props) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const heading = useRef<HTMLHeadingElement>(null);
  const open = openFlags(draft);
  useEffect(() => heading.current?.focus({ preventScroll: true }), []);

  async function confirm() {
    setBusy(true);
    setError("");
    try {
      await onConfirm();
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }

  return (
    <section
      className="panel fin"
      role="dialog"
      aria-labelledby="fin-title"
      onKeyDown={(e) => {
        if (e.key === "Escape") {
          e.stopPropagation();
          onCancel();
        }
      }}
    >
      <h2 id="fin-title" ref={heading} tabIndex={-1}>
        Finalize this procedure?
      </h2>
      <p>
        Finalizing records that staff reviewed it. The stamp changes to “Finalized” with today’s date, the Word file says
        “Finalized by staff”, and the draft can no longer be edited.
      </p>
      {open.length > 0 ? (
        <div className="fin-box">
          <h3>
            {open.length} {open.length === 1 ? "item is" : "items are"} still open
          </h3>
          <ul>
            {FLAG_GROUPS.map((g) => {
              const n = open.filter((f) => f.type === g.type).length;
              return n ? <li key={g.type}>{`${n} ${flagTypeName(g.type, n)}`}</li> : null;
            })}
          </ul>
          <p>They stay listed in section 12 and in the Word file.</p>
        </div>
      ) : (
        <p>Every item for staff has a decision.</p>
      )}
      {lessons.length > 0 ? (
        <div className="fin-box">
          <h3>Remembered for future drafts</h3>
          <p>
            TraceBright will remember {lessons.length === 1 ? "1 of your edits" : `${lessons.length} of your edits`} as MDRS
            practice:
          </p>
          <ul className="fin-lessons">
            {lessons.map((l) => (
              <li key={l.block_id}>
                {l.where}:{" "}
                {l.removed && l.added ? (
                  <>
                    <q>{clip(l.removed)}</q> becomes <q>{clip(l.added)}</q>
                  </>
                ) : l.added ? (
                  <>
                    added <q>{clip(l.added)}</q>
                  </>
                ) : (
                  <>
                    removed <q>{clip(l.removed)}</q>
                  </>
                )}
              </li>
            ))}
          </ul>
          <p className="muted">You can stop it using a lesson at any time on the Lessons page.</p>
        </div>
      ) : (
        <p className="muted">You made no edits that TraceBright will learn from.</p>
      )}
      {error && (
        <p className="field-error" role="alert">
          {error}
        </p>
      )}
      <div className="fin-row">
        <button type="button" className="btn" onClick={onCancel}>
          Go back
        </button>
        <button type="button" className="btn btn-primary" onClick={confirm} disabled={busy}>
          {busy ? "Finalizing…" : open.length > 0 ? `Finalize with ${open.length} open ${open.length === 1 ? "item" : "items"}` : "Finalize"}
        </button>
      </div>
    </section>
  );
}

export function FinalizedView({ draft, runId, finalizedOn, learned, notice }: { draft: Draft; runId: string; finalizedOn: string; learned: number | null; notice: string | null }) {
  const open = openFlags(draft).length;
  return (
    <section className="panel fin" aria-labelledby="done-title">
      <span className="done-mark" aria-hidden="true">
        <Icon name="check" />
      </span>
      <h2 id="done-title">Finalized by staff</h2>
      <p>
        {finalizedOn}. This procedure can no longer be changed.
        {open > 0 && ` ${open} open ${open === 1 ? "item stays" : "items stay"} listed in section 12 and in the Word file.`}
      </p>
      {notice ? (
        <p>{notice}</p>
      ) : learned ? (
        <p>
          TraceBright learned from {learned === 1 ? "your edit" : `your ${learned} edits`}. The next draft of this procedure will
          use {learned === 1 ? "it" : "them"} as MDRS practice.
        </p>
      ) : null}
      <div className="fin-row is-start">
        <WordButton runId={runId} title={draft.title} primary />
        <a className="btn btn-quiet" href={href({ page: "home" })}>
          Draft another
        </a>
      </div>
    </section>
  );
}
