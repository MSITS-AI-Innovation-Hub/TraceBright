// The stage: while a draft is made, the run drawn large is the main thing on the screen. The stage in progress
// is in focus; the clock, the usual time and the four counts stay in view. When the draft is ready the screen
// stays: the run settles and "Open the report" waits beside it. Nothing navigates by itself.
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useClient } from "../../api/context";
import type { RunStatus } from "../../api/types";
import { clockTime, friendlyDates } from "../../api/messages";
import { Icon } from "../../components/Icon";
import type { LiveRun } from "../../hooks/useLiveRun";
import { draftCounts, openFlags } from "../../lib/draft";
import { land } from "../../lib/flight";
import { duration } from "../../lib/format";
import { href, navigate } from "../../lib/router";
import { shallowEqual, useStore, type Store } from "../../lib/store";
import { Clock, Counters, FeedItem, QUIET_SECONDS, useNow } from "../light/Live";
import { deriveModel, type RunModel } from "../light/mapModel";
import { costNote, madeSeconds, storyLine } from "../light/Story";
import { madeLabel } from "../../lib/madeWith";
import { againInput, useModeNames, useOutside } from "../../lib/modes";
import { columnModes, focusOf, stageWords } from "./stageModel";
import { StageMap } from "./StageMap";

const sameModel = (a: RunModel | null, b: RunModel | null) => JSON.stringify(a) === JSON.stringify(b);

export interface StageReplay {
  date: string;
  speed: number;
  controls: ReactNode;
}

interface Props {
  store: Store<LiveRun>;
  runId: string;
  /** Played back from a saved timeline, never a new run. */
  replay?: StageReplay;
  onOpenReport: () => void;
  /** Open what is written so far, read-only. Absent in a replay. */
  onRead?: () => void;
}

function Quiet({ changedAt, words }: { changedAt: number; words: string }) {
  const now = useNow(1000);
  const quiet = Math.floor((now - changedAt) / 1000);
  if (quiet < QUIET_SECONDS) return null;
  return (
    <p className="stage-quiet" role="status">
      <Icon name="notice" />
      Still {words}. Nothing has changed for {duration(Math.floor(quiet / 5) * 5)}.
    </p>
  );
}

const STILL: Record<string, string> = { search: "searching", plan: "planning", read: "reading", write: "writing", check: "checking", queued: "starting" };

function Failure({ status }: { status: RunStatus }) {
  const client = useClient();
  const choice = useOutside().allowed;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const problem = status.error;
  async function again() {
    setBusy(true);
    try {
      const { run_id } = await client.startRun(againInput(status));
      navigate({ page: "run", runId: run_id });
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }
  return (
    <section className="stage-card is-failed" aria-labelledby="stage-card-h" role="alert">
      <h2 id="stage-card-h" className="card-h">
        TraceBright could not finish this draft.
      </h2>
      <p className="card-text">{friendlyDates(problem?.message ?? "")}</p>
      {(problem?.saved || problem?.next_step) && (
        <dl className="card-facts">
          {problem.saved && (
            <div>
              <dt>What was saved</dt>
              <dd>{problem.saved}</dd>
            </div>
          )}
          {problem.next_step && (
            <div>
              <dt>What to do next</dt>
              <dd>{problem.next_step}</dd>
            </div>
          )}
        </dl>
      )}
      {error && <p className="field-error">{error}</p>}
      <p className="card-row">
        <button type="button" className="btn btn-primary" onClick={again} aria-busy={busy || undefined}>
          {busy ? "Starting…" : "Try again"}
        </button>
        <a className="btn btn-quiet" href={href({ page: "home" })}>
          Start a different request
        </a>
        {choice && <a href={href({ page: "settings" })}>Settings</a>}
      </p>
    </section>
  );
}

function Ready({ store, runId, replay, onOpenReport }: { store: Store<LiveRun>; runId: string; replay?: StageReplay; onOpenReport: () => void }) {
  const view = useStore(store, (s) => s.view!, Object.is);
  const button = useRef<HTMLButtonElement>(null);
  const draft = view.draft!;
  const c = draftCounts(draft);
  const open = openFlags(draft).length;
  const made = storyLine(view.status, draft);
  const note = costNote(view.status);
  useEffect(() => {
    if (!replay) button.current?.focus({ preventScroll: true });
  }, [replay]);
  return (
    <section className="stage-card is-ready" aria-labelledby="stage-card-h">
      {replay && (
        <p className="card-kicker">
          <Icon name="restart" />
          End of the replay
        </p>
      )}
      <h2 id="stage-card-h" className="card-h is-title">
        {draft.title}
      </h2>
      {made && (
        <p className="card-made num" title={note ?? undefined}>
          {made}
        </p>
      )}
      <ul className="card-numbers num">
        <li>
          <span className="tick is-key" aria-hidden="true">
            <Icon name="check" />
          </span>
          <span>
            <b>
              {c.verified} of {c.citations}
            </b>{" "}
            quotes found word for word
          </span>
        </li>
        {c.needsReview > 0 && (
          <li>
            <span className="tick is-miss is-key" aria-hidden="true">
              <Icon name="miss" />
            </span>
            <span>
              <b>{c.needsReview}</b> {c.needsReview === 1 ? "quote needs" : "quotes need"} review
            </span>
          </li>
        )}
        <li>
          <span className="card-flag" aria-hidden="true">
            <Icon name="flag" />
          </span>
          <span>
            <b>{open}</b> {open === 1 ? "item" : "items"} for staff to decide
          </span>
        </li>
      </ul>
      <p className="card-row">
        <button ref={button} type="button" className="btn btn-primary btn-big" onClick={onOpenReport}>
          Open the report
          <Icon name="next" />
        </button>
        {!replay && (
          <a className="btn btn-quiet" href={href({ page: "replay", runId })}>
            <Icon name="restart" />
            Replay
          </a>
        )}
      </p>
      {/* The mode and the models are said once, in the facts above the stage (lib/madeWith). */}
      <p className="card-note">Advisory until staff finalize it.</p>
    </section>
  );
}

export function Stage({ store, runId, replay, onOpenReport, onRead }: Props) {
  useModeNames();
  const view = useStore(store, (s) => s.view, Object.is);
  const changedAt = useStore(store, (s) => s.changedAt, Object.is);
  const at = useStore(store, (s) => (s.clock === undefined ? null : Math.floor(s.clock)), Object.is);
  const model = useStore(store, (s) => (s.view ? deriveModel(s.view.status, s.view.draft) : null), sameModel);
  const head = useStore(
    store,
    (s) => ({
      request: s.view?.status.request ?? "",
      started: s.view?.status.started ?? null,
      // What makes it, said once: the mode and the models used.
      made: s.view ? madeLabel(s.view.draft, s.view.status) : "",
      title: s.view?.draft?.title ?? null,
    }),
    shallowEqual,
  );
  const [feedOpen, setFeedOpen] = useState(false);
  const status = view?.status ?? null;
  const draft = view?.draft ?? null;
  const focus = model && status ? focusOf(model, status) : "queued";
  const modes = useMemo(() => (model ? columnModes(model, focus) : null), [model, focus]);
  const words = model ? stageWords(focus, model) : "Starting";

  useEffect(() => {
    if (!feedOpen) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setFeedOpen(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [feedOpen]);

  const done = focus === "done";
  const failed = focus === "failed";
  const activity = status?.activity ?? [];
  const lastAct = activity[activity.length - 1];
  const notices = status?.notices ?? [];
  const switched = notices.filter((n) => /daily limit|stopped answering/.test(n.message)).at(-1);
  const other = notices.filter((n) => n !== switched).at(-1);
  const ready = model?.ready.length ?? 0;
  // Once it is over the clock stops, on the same time the made-in line gives.
  const over = failed || done;
  const took = status && done ? madeSeconds(status) : NaN;

  return (
    <div className={`stage is-${focus}${replay ? " is-replay" : ""}`}>
      <header className="stage-head">
        <div className="stage-who">
          <p className={`stamp${failed ? " is-failed" : done && !replay ? " is-final-soft" : ""}${replay ? " is-replay" : ""}`}>
            <b>{replay ? "Replay" : failed ? "Stopped" : done ? "Ready" : "Drafting"}</b>
            <span>
              {replay
                ? `Of the run from ${replay.date}, at ${replay.speed}x. Not a new run.`
                : done
                  ? "Written and checked; staff review it in the report"
                  : failed
                    ? "Could not finish"
                    : "The document opens when it is ready"}
            </span>
          </p>
          {head.request ? (
            <h1 className="epigraph stage-request" ref={(el) => land(el, `“${head.request}”`)}>
              “{head.request}”
            </h1>
          ) : (
            <span className="skel skel-line" />
          )}
          <p className="stage-meta">
            {head.title ? <span className="stage-title">{head.title}</span> : null}
            {head.started ? `Started ${clockTime(head.started)}` : "Starting"}
            {head.made ? ` · ${head.made}` : ""}
          </p>
        </div>
        <div className="stage-time">
          {status && <Clock started={status.started} ended={over ? (activity.at(-1)?.time ?? status.updated) : null} typical={status.typical_seconds ?? null} at={done && Number.isFinite(took) ? took : at} stopped={failed} />}
          {status && <Counters status={status} draft={draft} />}
        </div>
      </header>

      <div className="stage-now">
        <h2 className="stage-words" aria-live="off">
          {words}
        </h2>
        {!done && !failed && at === null && <Quiet changedAt={changedAt} words={STILL[focus] ?? "working"} />}
        {switched && (
          <p className="stage-notice is-switch">
            <Icon name="notice" />
            {friendlyDates(switched.message)}
          </p>
        )}
        {!switched && other && !done && (
          <p className="stage-notice">
            <Icon name="notice" />
            {friendlyDates(other.message)}
          </p>
        )}
      </div>

      <div className={`stage-sheet${done || failed ? " has-card" : ""}`}>
        {model && status && modes ? (
          <StageMap model={model} status={status} draft={draft} focus={focus} modes={modes} settled={done} />
        ) : (
          <div className="stage-map is-loading" aria-busy="true" />
        )}
        {done && draft && <Ready store={store} runId={runId} replay={replay} onOpenReport={onOpenReport} />}
        {failed && status && <Failure status={status} />}
      </div>

      <footer className="stage-foot">
        {replay ? (
          replay.controls
        ) : (
          <>
            <p className="stage-last">
              {lastAct ? (
                <>
                  <span className="stage-last-k">Latest</span>
                  <span className="stage-last-x">{friendlyDates(lastAct.kind === "finding" ? `Found word for word in ${lastAct.citation ?? "a source"}` : lastAct.text)}</span>
                </>
              ) : (
                <span className="muted">{done || failed ? "This run kept no list of what happened." : "Nothing has happened yet."}</span>
              )}
            </p>
            {activity.length > 0 && (
              <button type="button" className="link-btn" aria-expanded={feedOpen} onClick={() => setFeedOpen((o) => !o)}>
                {feedOpen ? "Hide what happened" : `What happened, ${activity.length} ${activity.length === 1 ? "event" : "events"}`}
              </button>
            )}
            {onRead && !done && (
              <button type="button" className="btn btn-sm stage-read" onClick={onRead} disabled={ready === 0}>
                <Icon name="section" />
                {ready === 0 ? "Nothing written yet" : `Read what is written so far, ${ready} of 12`}
              </button>
            )}
          </>
        )}
      </footer>

      {feedOpen && status && (
        <aside className="stage-feed" aria-label="What happened">
          <p className="stage-feed-h">
            What happened
            <button type="button" className="btn btn-sm btn-quiet btn-icon" aria-label="Close" onClick={() => setFeedOpen(false)}>
              <Icon name="close" />
            </button>
          </p>
          <ol className="feed">
            {[...activity].reverse().map((a, i) => (
              <FeedItem key={`${a.time}-${i}`} a={a} started={status.started} isNew={false} />
            ))}
          </ol>
        </aside>
      )}
      <p className="visually-hidden" aria-live="polite">
        {model ? `${words}. ${ready} of 12 sections written and checked.` : ""}
      </p>
    </div>
  );
}
