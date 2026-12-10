// Lessons: the staff edits later drafts of the same procedure follow, marked MDRS practice. Grouped by procedure; each
// shows the part, the words before and after, who decided and when, what the part cited, any doubt code has about
// it, whether a later edit replaced it, where it has been used since, and a button to stop using it. Where the drafts
// it came from and was used in share a title, each says its date, so they can be told apart.
import { useEffect, useState } from "react";
import { useClient } from "../api/context";
import type { LessonView, RunSummary } from "../api/types";
import { shortDate } from "../api/messages";
import { Icon } from "../components/Icon";
import { Change } from "../desk/light/Practice";
import { Tag } from "../desk/quotes/marks";
import { versionName } from "../lib/drafts";
import { useCached } from "../lib/cache";
import { keys } from "../lib/reads";
import { href } from "../lib/router";

interface Group {
  key: string;
  name: string;
  /** From a typed request: no board procedure, so a model picks whether it fits a later typed request. */
  typed: boolean;
  lessons: LessonView[];
}

/** Lessons by procedure, in the order the newest lesson of each arrives; within one, those in use first. */
export function groupLessons(lessons: LessonView[]): Group[] {
  const groups = new Map<string, Group>();
  for (const lesson of lessons) {
    const typed = !lesson.procedure_id;
    const key = typed ? `typed:${lesson.procedure}` : `board:${lesson.procedure_id}`;
    const group = groups.get(key) ?? { key, name: (typed ? null : lesson.procedure_name) || lesson.procedure, typed, lessons: [] };
    group.lessons.push(lesson);
    groups.set(key, group);
  }
  for (const group of groups.values()) {
    group.lessons = [...group.lessons.filter((l) => !l.replaced_by), ...group.lessons.filter((l) => l.replaced_by)];
  }
  return [...groups.values()];
}

/** A draft named by its title, and by its date too when another draft on the same lesson has the same title. */
interface Named {
  run_id: string;
  title: string;
  /** "Finalized Nov 24, 2026", "Draft Nov 26, 2026"; null when the page does not know the draft's date. */
  when: string | null;
}

/** The drafts a lesson names (where it came from, then where it was used), each with its date when titles repeat. */
export function namedDrafts(lesson: LessonView, runs: ReadonlyMap<string, RunSummary>): { from: Named; used: Named[] } {
  const dated = (run_id: string): string | null => {
    const run = runs.get(run_id);
    return run ? versionName({ state: run.state, started: run.started, finalized: run.state === "finalized" ? run.updated : null }) : null;
  };
  const from: Named = { run_id: lesson.run_id, title: lesson.procedure, when: `Finalized ${shortDate(lesson.date)}` };
  const used: Named[] = lesson.used_by.map((u) => ({ run_id: u.run_id, title: u.title, when: dated(u.run_id) }));
  const all = [from, ...used];
  const key = (t: string) => t.trim().toLowerCase();
  const repeated = (n: Named) => all.filter((m) => key(m.title) === key(n.title)).length > 1;
  return {
    from: repeated(from) ? from : { ...from, when: null },
    used: used.map((u) => (repeated(u) ? u : { ...u, when: null })),
  };
}

function Draft({ draft }: { draft: Named }) {
  return (
    <>
      <a href={href({ page: "run", runId: draft.run_id })}>{draft.title}</a>
      {draft.when && <span className="lesson-when"> · {draft.when}</span>}
    </>
  );
}

function Links({ runs }: { runs: Named[] }) {
  return (
    <>
      {runs.map((u, i) => (
        <span key={u.run_id}>
          {i > 0 && ", "}
          <Draft draft={u} />
        </span>
      ))}
    </>
  );
}

function LessonItem({
  lesson,
  headingId,
  restores,
  runs,
  onRemove,
}: {
  lesson: LessonView;
  headingId: string;
  /** The drafts the page knows, for their dates. */
  runs: ReadonlyMap<string, RunSummary>;
  /** The earlier lessons this one replaces that are still listed: removing it makes them apply again. */
  restores: LessonView[];
  onRemove: (id: string) => Promise<void>;
}) {
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const replaced = lesson.replaced_by ?? null;
  const cited = lesson.cited ?? [];
  const named = namedDrafts(lesson, runs);
  return (
    <li className={`lesson${replaced ? " is-replaced" : ""}`} aria-labelledby={lesson.where ? headingId : undefined}>
      <div className="lesson-top">
        <div className="lesson-id">
          {lesson.where && (
            <h3 className="lesson-part" id={headingId}>
              {lesson.where}
            </h3>
          )}
          <p className="lesson-tags">
            <Tag kind="practice">MDRS practice</Tag>
            {lesson.doubt && <Tag kind="review">Needs review</Tag>}
            {replaced && <Tag kind="plain">Replaced</Tag>}
            <span className="lesson-who">Staff edit, {shortDate(lesson.date)}</span>
          </p>
        </div>
        {!asking && (
          <button
            type="button"
            className="btn btn-sm"
            aria-label={`Remove lesson${lesson.where ? ` on ${lesson.where}` : ""}`}
            onClick={() => setAsking(true)}
          >
            Remove
          </button>
        )}
      </div>
      <Change before={lesson.before} after={lesson.after} />
      {lesson.doubt && (
        <p className="lesson-doubt">
          <Icon name="tri" />
          <span>{lesson.doubt}</span>
        </p>
      )}
      <dl className="lesson-facts">
        <div>
          <dt>From</dt>
          <dd>
            <Draft draft={named.from} />
          </dd>
        </div>
        {cited.length > 0 && (
          <div>
            <dt>Cited</dt>
            <dd>{cited.join("; ")}</dd>
          </div>
        )}
        {replaced && (
          <div>
            <dt>Replaced by</dt>
            <dd>Staff edit, {shortDate(replaced.date)}</dd>
          </div>
        )}
        <div>
          <dt>Used in</dt>
          <dd>{named.used.length === 0 ? <span className="muted">Not yet</span> : <Links runs={named.used} />}</dd>
        </div>
        {lesson.staff_note && (
          <div>
            <dt>Note</dt>
            <dd>{lesson.staff_note}</dd>
          </div>
        )}
      </dl>
      {asking && (
        <div className="confirm" role="group" aria-label="Confirm removal">
          <p>Stop using this lesson? Drafts that already used it keep their words.</p>
          {restores.map((earlier) => (
            <p key={earlier.lesson_id} className="confirm-also">
              The earlier edit of {shortDate(earlier.date)} will be followed again.
            </p>
          ))}
          <div className="confirm-row">
            <button
              type="button"
              className="btn btn-sm btn-danger"
              autoFocus
              aria-busy={busy || undefined}
              onClick={async () => {
                setBusy(true);
                try {
                  await onRemove(lesson.lesson_id);
                } catch (e) {
                  setError((e as Error).message);
                  setBusy(false);
                }
              }}
            >
              Remove lesson
            </button>
            <button type="button" className="btn btn-sm btn-quiet" onClick={() => setAsking(false)}>
              Keep
            </button>
          </div>
          {error && <p className="field-error">{error}</p>}
        </div>
      )}
    </li>
  );
}

export function Lessons() {
  const client = useClient();
  const lessons = useCached(client, keys.lessons, () => client.getLessons());
  // The drafts' dates, archived ones included, to tell apart drafts with the same title. Without them, titles alone.
  const known = useCached(client, keys.runs(true), () => client.listRuns({ archived: true }));
  const runs = new Map((known.data ?? []).map((r) => [r.run_id, r] as const));
  useEffect(() => {
    document.title = "Lessons · TraceBright";
  }, []);

  async function remove(id: string) {
    await client.removeLesson(id);
    // An earlier lesson the removed one replaced applies again.
    lessons.setData(
      (lessons.data ?? [])
        .filter((l) => l.lesson_id !== id)
        .map((l) => (l.replaced_by?.lesson_id === id ? { ...l, replaced_by: null } : l)),
    );
  }

  const groups = lessons.data ? groupLessons(lessons.data) : [];
  return (
    <div className="page-sheet">
      <header className="page-head">
        <h1>Lessons</h1>
        <p className="lede">What later drafts learn from staff edits: MDRS practice, not law.</p>
      </header>
      {lessons.loading && !lessons.data ? (
        <ul className="lesson-list" aria-busy="true" aria-label="Loading lessons">
          {[0, 1].map((i) => (
            <li key={i} className="lesson is-placeholder">
              <span className="skel skel-short" />
              <span className="skel" />
              <span className="skel" />
            </li>
          ))}
        </ul>
      ) : lessons.error && !lessons.data ? (
        <p className="field-error">{lessons.error.message}</p>
      ) : groups.length === 0 ? (
        <div className="empty-state">
          <p className="empty-h">Nothing learned yet.</p>
          <p className="muted">Lessons appear when staff edit a draft of a procedure on the board and finalize it.</p>
        </div>
      ) : (
        groups.map((group, g) => (
          <section key={group.key} className="lessons-group" aria-labelledby={`lessons-group-${g}`}>
            <h2 className="list-h" id={`lessons-group-${g}`}>
              {group.name} <span className="num muted">{group.lessons.length}</span>
            </h2>
            <p className="lessons-scope">
              {group.typed
                ? "Typed request. Offered only to typed requests; the model judges whether it fits."
                : "Used only by later drafts of this procedure."}
            </p>
            <ul className="lesson-list">
              {group.lessons.map((l, i) => (
                <LessonItem
                  key={l.lesson_id}
                  lesson={l}
                  headingId={`lesson-${g}-${i}`}
                  restores={(lessons.data ?? []).filter((other) => (l.replaces ?? []).includes(other.lesson_id))}
                  runs={runs}
                  onRemove={remove}
                />
              ))}
            </ul>
          </section>
        ))
      )}
    </div>
  );
}
