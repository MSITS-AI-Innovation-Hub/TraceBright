// The lesson an MDRS practice part follows: the staff edit it came from.
import type { Lesson } from "../../api/types";
import { shortDate } from "../../api/messages";
import { changeSpans } from "../../lib/lessons";
import { href } from "../../lib/router";

export function Change({ before, after }: { before: string; after: string }) {
  const spans = changeSpans(before, after);
  return (
    <div className="change">
      <p className="change-before">
        <span className="change-label">Before</span>
        {spans.before[0]}
        {spans.before[1] && <del>{spans.before[1]}</del>}
        {spans.before[2]}
      </p>
      <p className="change-after">
        <span className="change-label">After</span>
        {spans.after[0]}
        {spans.after[1] && <ins>{spans.after[1]}</ins>}
        {spans.after[2]}
      </p>
    </div>
  );
}

export function PracticeView({ lessons, where }: { lessons: Lesson[] | null; where: string }) {
  return (
    <section className="panel practice" aria-labelledby="practice-title">
      <p className="src-cite">{where}</p>
      <h2 className="src-title" id="practice-title" tabIndex={-1}>
        MDRS practice
      </h2>
      <p className="status-note">This wording comes from an earlier staff edit. It is practice, not law, and has no citation.</p>
      {lessons === null && (
        <div aria-busy="true" aria-label="Loading the lesson">
          <span className="skel" style={{ width: "80%" }} />
          <span className="skel" style={{ width: "60%" }} />
        </div>
      )}
      {lessons?.length === 0 && (
        <p className="muted">
          The lesson is no longer in Lessons: staff removed it after the draft was written. The draft keeps its words, still
          marked as MDRS practice.
        </p>
      )}
      {(lessons ?? []).map((l) => (
        <div key={l.lesson_id} className="practice-item">
          <p className="practice-meta">
            {l.procedure}, staff edit on {shortDate(l.date)}
          </p>
          <Change before={l.before} after={l.after} />
          {l.staff_note && <p className="muted">Note: {l.staff_note}</p>}
        </div>
      ))}
      <a className="link-btn" href={href({ page: "lessons" })}>
        See all lessons
      </a>
    </section>
  );
}
