// The light table while a draft is made: the clock, four counts, the library strips, the researchers and
// what just happened. Everything here comes from the run's status; nothing is guessed. It follows the
// status on its own, so the document beside it does not render again each second.
import { useEffect, useRef, useState } from "react";
import type { Activity, Draft, RunStatus } from "../../api/types";
import { counts } from "./counts";
import { RunMap } from "./RunMap";
import { storyLine } from "./Story";

export { counts };
import { friendlyDates } from "../../api/messages";
import { Icon, type IconName } from "../../components/Icon";
import { aboutMinutes, clock, duration } from "../../lib/format";
import { useStore, type Store } from "../../lib/store";
import type { LiveRun } from "../../hooks/useLiveRun";
import { Strips, type StripRow } from "./Strips";

/** How long without any change before the page says so. */
export const QUIET_SECONDS = 20;

export function useNow(every: number, on = true): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!on) return;
    const id = setInterval(() => setNow(Date.now()), every);
    return () => clearInterval(id);
  }, [every, on]);
  return now;
}

const HEADINGS: Record<string, string> = {
  queued: "Starting",
  planning: "Planning the research",
  researching: "Reading the library",
  writing: "Writing the draft",
  checking: "Checking every quote",
  failed: "What happened",
  ready: "Ready",
  finalized: "Ready",
};

export function Clock({ started, ended, typical, at, stopped = false }: { started: string; ended: string | null; typical: number | null; at: number | null; stopped?: boolean }) {
  const now = useNow(1000, !ended && at === null);
  const seconds = at ?? ((ended ? Date.parse(ended) : now) - Date.parse(started)) / 1000;
  const over = typical && !ended && seconds > typical * 2;
  return (
    <p className="clock">
      <span className="clock-t num" aria-label={ended ? duration(seconds) : `${duration(seconds)} so far`}>
        {clock(seconds)}
      </span>
      {ended ? (
        <span>{stopped ? "until it stopped" : "start to finish"}</span>
      ) : over ? (
        <span>longer than usual</span>
      ) : typical ? (
        <span>usually about {aboutMinutes(typical)}</span>
      ) : null}
    </p>
  );
}

/** Says so plainly when the status has not changed for a while. */
function Quiet({ changedAt }: { changedAt: number }) {
  const now = useNow(5000);
  const quiet = Math.floor((now - changedAt) / 1000);
  if (quiet < QUIET_SECONDS) return null;
  return (
    <p className="quiet" role="status">
      <Icon name="notice" />
      No update for {duration(Math.floor(quiet / 5) * 5)}. A run always ends ready, or stopped with a reason.
    </p>
  );
}

export function Counters({ status, draft }: { status: RunStatus; draft: Draft | null }) {
  const c = counts(status, draft);
  const cell = (n: number, words: string, tone = "") => (
    <div className={`ctr${tone}`}>
      <dt>{words}</dt>
      <dd className="num">{n}</dd>
    </div>
  );
  return (
    <dl className="ctrs" aria-label="So far">
      {cell(c.read, "sections read")}
      {cell(c.found, "quotes found")}
      {cell(c.checked, "quotes checked")}
      {cell(c.missed, "not found", c.missed > 0 ? " is-miss" : "")}
    </dl>
  );
}

const FEED_GLYPH: Record<Activity["kind"], IconName> = {
  plan: "plan",
  search: "search",
  read: "read",
  finding: "check",
  wrote: "edited",
  checked: "section",
  notice: "notice",
};

export function FeedItem({ a, started, isNew, onOpen }: { a: Activity; started: string; isNew: boolean; onOpen?: (ref: string) => void }) {
  const at = clock((Date.parse(a.time) - Date.parse(started)) / 1000);
  const marked = a.kind === "checked" && /marked for staff/.test(a.text);
  return (
    <li className={`k-${a.kind}${isNew ? " is-new" : ""}`}>
      <span className="f-t num">{at}</span>
      <span className="f-g" aria-hidden="true">
        <Icon name={FEED_GLYPH[a.kind]} />
      </span>
      <span className={`f-x${marked ? " is-marked" : ""}`}>
        {a.kind === "finding" && a.quote ? (
          <>
            <b>Found word for word</b> in{" "}
            {a.section_ref && onOpen ? (
              <button type="button" className="link-btn" onClick={() => onOpen(a.section_ref!)}>
                {a.citation ?? "the source"}
              </button>
            ) : (
              (a.citation ?? "the source")
            )}
            <span className="f-q">
              <mark className="lit">{a.quote}</mark>
            </span>
          </>
        ) : (
          friendlyDates(a.text)
        )}
      </span>
    </li>
  );
}

export function Feed({ activity, started, onOpen, title = "What just happened", open: startOpen = true }: { activity: Activity[]; started: string; onOpen?: (ref: string) => void; title?: string; open?: boolean }) {
  const [all, setAll] = useState(false);
  const since = useRef(Date.now());
  const newest = [...activity].reverse();
  const shown = all ? newest : newest.slice(0, 12);
  const body = (
    <>
      <ol className="feed">
        {shown.map((a, i) => (
          <FeedItem key={`${a.time}-${a.kind}-${a.text}-${i}`} a={a} started={started} isNew={Date.parse(a.time) > since.current} onOpen={onOpen} />
        ))}
      </ol>
      {newest.length > 12 && (
        <button type="button" className="link-btn" aria-expanded={all} onClick={() => setAll((x) => !x)}>
          {all ? "Show the latest only" : `Show all ${newest.length}`}
        </button>
      )}
    </>
  );
  if (!startOpen) {
    return (
      <details className="log">
        <summary>
          <Icon name="chevron" />
          {title}
          <span className="num muted"> {activity.length} events</span>
        </summary>
        {body}
      </details>
    );
  }
  return (
    <section className="feed-wrap" aria-label={title}>
      <h3 className="feed-h">
        {title}
        <span className="num">{activity.length} events</span>
      </h3>
      {body}
    </section>
  );
}

export function Notices({ notices, title }: { notices: RunStatus["notices"]; title: string }) {
  const [all, setAll] = useState(false);
  if (notices.length === 0) return null;
  const shown = all || notices.length <= 4 ? notices : notices.slice(0, 3);
  return (
    <section className="notices" aria-label={title}>
      <h3 className="notices-h">{title}</h3>
      <ul>
        {shown.map((n, i) => (
          <li key={i}>
            <Icon name="notice" />
            <span>{friendlyDates(n.message)}</span>
          </li>
        ))}
      </ul>
      {notices.length > 4 && (
        <button type="button" className="link-btn" aria-expanded={all} onClick={() => setAll((a) => !a)}>
          {all ? "Show fewer" : `Show ${notices.length - shown.length} more`}
        </button>
      )}
    </section>
  );
}

/** The strips as the status draws them. */
export function liveRows(status: RunStatus): StripRow[] {
  return (status.sources ?? []).map((s) => {
    const found = new Map<number, string | undefined>();
    s.found.forEach((p, i) => found.set(p, s.found_refs?.[i]));
    const readRefs = new Map<number, string>();
    s.read.forEach((p, i) => s.read_refs?.[i] && readRefs.set(p, s.read_refs[i]));
    return {
      readRefs,
      id: s.source_id,
      title: s.title,
      status: s.status,
      count: s.section_count,
      read: new Set(s.read),
      found,
      counts: { read: s.read.length, quoted: s.found.length },
    };
  });
}

/** Notices the feed does not already show (it keeps only the latest 60 events). */
export function noticesNotInFeed(status: RunStatus): RunStatus["notices"] {
  const said = new Set((status.activity ?? []).filter((a) => a.kind === "notice").map((a) => a.text));
  return status.notices.filter((n) => !said.has(n.message) && !said.has(n.message.slice(0, 137) + "..."));
}

interface LiveProps {
  store: Store<LiveRun>;
  onOpen: (ref: string) => void;
  labelOf: (ref: string) => string;
}

export function LiveLight({ store, onOpen, labelOf }: LiveProps) {
  const status = useStore(store, (s) => s.view?.status ?? null, Object.is);
  const draft = useStore(store, (s) => s.view?.draft ?? null, Object.is);
  const changedAt = useStore(store, (s) => s.changedAt, Object.is);
  const at = useStore(store, (s) => (s.clock === undefined ? null : Math.floor(s.clock)), Object.is);
  if (!status) {
    return (
      <div className="live" aria-busy="true">
        <div className="lt-h">
          <h2>Starting</h2>
        </div>
        <div className="panel skeleton-panel" />
      </div>
    );
  }
  const ended = status.state === "failed";
  const rows = liveRows(status);
  const activity = status.activity ?? [];
  const extra = noticesNotInFeed(status);
  return (
    <div className="live">
      <div className="lt-h">
        <h2>{HEADINGS[status.state] ?? "Working"}</h2>
        <Clock started={status.started} ended={ended ? status.updated : null} typical={status.typical_seconds ?? null} at={at} stopped={ended} />
      </div>
      {!ended && at === null && <Quiet changedAt={changedAt} />}
      <RunMap store={store} />
      <Counters status={status} draft={draft} />
      {rows.length > 0 && <Strips rows={rows} label="Sources read so far" onOpen={onOpen} labelOf={labelOf} />}
      {extra.length > 0 && <Notices notices={extra} title="Worked around" />}
      {status.state === "ready" && storyLine(status, draft) && <p className="record num">{storyLine(status, draft)}</p>}
      {activity.length > 0 && <Feed activity={activity} started={status.started} onOpen={onOpen} />}
    </div>
  );
}
