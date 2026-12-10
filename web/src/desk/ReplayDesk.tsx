// Replay of a real run: the saved snapshots and activity played back on the very same stage as a live run, at
// real speed or 2x or 4x, always labelled as a replay. Pause, scrub, restart; no network once the timeline and
// the draft are loaded. It ends on the finished stage and stays there; the report opens when asked.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useClient } from "../api/context";
import type { Draft, RunStatus, RunView, Timeline } from "../api/types";
import { shortDate } from "../api/messages";
import { BarMid } from "../components/BarSlots";
import { Frame } from "../components/Frame";
import { Icon } from "../components/Icon";
import type { LiveRun } from "../hooks/useLiveRun";
import { clock } from "../lib/format";
import { href, navigate } from "../lib/router";
import { createStore, type Store } from "../lib/store";
import { loadTimeline } from "../lib/timelines";
import { announce } from "../lib/toast";
import { keepRun, keptRun } from "../lib/reads";
import { useAsync } from "../lib/useAsync";
import { Stage } from "./stage/Stage";
import { legacyStage } from "./show/legacy";
import { RunShow } from "./show/RunShow";

const SPEEDS = [1, 2, 4];
const KEPT = 60;

/** The run at any moment of its timeline, as the live screen would have seen it. */
export function makePlayer(timeline: Timeline, final: RunView) {
  const statuses: RunStatus[] = [];
  let merged: Partial<RunStatus> = {};
  for (const snap of timeline.snapshots) {
    merged = { ...merged, ...snap.status };
    statuses.push(merged as RunStatus);
  }
  const start = Date.parse(timeline.started);
  const times = timeline.activity.map((a) => (Date.parse(a.time) - start) / 1000);
  const last = timeline.snapshots[timeline.snapshots.length - 1]?.t ?? 0;
  const duration = Math.max(last, (Date.parse(timeline.finished) - start) / 1000 || 0);
  // The draft as the agent wrote it when the timeline has it; today's draft (staff edits and all) when not.
  const written = timeline.draft ?? final.draft;
  const drafts = new Map<string, Draft | null>();
  const partial = (ready: number[]): Draft | null => {
    const key = ready.join(",");
    if (!drafts.has(key)) {
      const d = written;
      if (!d || ready.length === 0) drafts.set(key, null);
      else {
        const sections = d.sections.filter((s) => ready.includes(s.number));
        const blocks = new Set(sections.flatMap((s) => s.blocks.map((b) => b.block_id)));
        drafts.set(key, { ...d, sections, flags: d.flags.filter((f) => (f.block_id ? blocks.has(f.block_id) : ready.includes(12))), state: "draft" });
      }
    }
    return drafts.get(key)!;
  };
  const store: Store<LiveRun> = createStore<LiveRun>({ view: null, error: null, changedAt: Date.now(), clock: 0 });
  let shown = { snap: -1, acts: -1, second: -1 };

  function seek(t: number) {
    let snap = -1;
    for (let i = 0; i < timeline.snapshots.length && timeline.snapshots[i].t <= t; i++) snap = i;
    snap = Math.max(0, snap);
    let acts = 0;
    while (acts < times.length && times[acts] <= t) acts++;
    const second = Math.floor(t);
    if (snap === shown.snap && acts === shown.acts && second === shown.second) return;
    shown = { snap, acts, second };
    // The finished state waits for the very end, so the replay ends on the finished draft itself.
    const status = statuses[snap];
    const done = status.state === "ready" || status.state === "finalized";
    const state = done && t < duration ? "checking" : status.state;
    const view: RunView = {
      status: { ...status, state, activity: timeline.activity.slice(Math.max(0, acts - KEPT), acts) },
      draft: partial(status.sections_ready ?? []),
    };
    store.set({ view, error: null, changedAt: Date.now(), clock: t, history: timeline.activity.slice(0, acts) });
  }
  seek(0);
  return { store, seek, duration, ownDraft: Boolean(timeline.draft) };
}

function Controls({ t, duration, playing, speed, onPlay, onSeek, onSpeed, onRestart, runId, date, ownDraft }: {
  ownDraft: boolean;
  t: number;
  duration: number;
  playing: boolean;
  speed: number;
  onPlay: () => void;
  onSeek: (t: number) => void;
  onSpeed: (s: number) => void;
  onRestart: () => void;
  runId: string;
  date: string;
}) {
  return (
    <section className="panel replay" aria-label="Replay">
      <p className="replay-h">
        <b>Replay of the run from {date}</b>
        <a className="link-btn" href={href({ page: "run", runId })}>
          Leave the replay
        </a>
      </p>
      <div className="replay-row">
        <button type="button" className="btn btn-sm btn-icon" onClick={onPlay} aria-label={playing ? "Pause the replay" : "Play the replay"}>
          <Icon name={playing ? "pause" : "play"} />
        </button>
        <button type="button" className="btn btn-sm btn-icon btn-quiet" onClick={onRestart} aria-label="Replay from the start">
          <Icon name="restart" />
        </button>
        <span className="num replay-t">{clock(Math.round(t))}</span>
        <input
          type="range"
          className="replay-scrub"
          min={0}
          max={Math.ceil(duration)}
          step={1}
          value={Math.floor(t)}
          aria-label="Replay position"
          aria-valuetext={`${clock(Math.round(t))} of ${clock(Math.round(duration))}`}
          onChange={(e) => onSeek(Number(e.target.value))}
        />
        <span className="num replay-t">{clock(Math.round(duration))}</span>
        <span className="replay-speed" role="group" aria-label="Speed">
          {SPEEDS.map((s) => (
            <button key={s} type="button" className="btn btn-sm" aria-pressed={speed === s} onClick={() => onSpeed(s)}>
              {s}x
            </button>
          ))}
        </span>
      </div>
      {!ownDraft && <p className="replay-note">The draft as first written was not kept with this run, so its sections are shown as they read now.</p>}
    </section>
  );
}

/** The replay's controls in the bar above the run screen: play or pause, from the start, the position, the speed. */
function BarControls({ t, duration, playing, speed, onPlay, onSeek, onSpeed, onRestart, runId, ownDraft }: {
  ownDraft: boolean;
  t: number;
  duration: number;
  playing: boolean;
  speed: number;
  onPlay: () => void;
  onSeek: (t: number) => void;
  onSpeed: (s: number) => void;
  onRestart: () => void;
  runId: string;
}) {
  return (
    <div className="rs-replay" role="group" aria-label="Replay">
      <button type="button" className="btn btn-sm btn-icon" onClick={onPlay} aria-label={playing ? "Pause the replay" : "Play the replay"}>
        <Icon name={playing ? "pause" : "play"} />
      </button>
      <button type="button" className="btn btn-sm btn-icon btn-quiet" onClick={onRestart} aria-label="Replay from the start">
        <Icon name="restart" />
      </button>
      <span className="num rs-replay-t">{clock(Math.round(t))}</span>
      <input
        type="range"
        className="rs-replay-scrub"
        min={0}
        max={Math.ceil(duration)}
        step={1}
        value={Math.floor(t)}
        aria-label="Replay position"
        aria-valuetext={`${clock(Math.round(t))} of ${clock(Math.round(duration))}`}
        onChange={(e) => onSeek(Number(e.target.value))}
      />
      <span className="num rs-replay-t">{clock(Math.round(duration))}</span>
      <span className="rs-replay-speed" role="group" aria-label="Speed">
        {SPEEDS.map((s) => (
          <button key={s} type="button" className="btn btn-sm" aria-pressed={speed === s} onClick={() => onSpeed(s)}>
            {s}x
          </button>
        ))}
      </span>
      {!ownDraft && <span className="rs-replay-note" title="The draft as first written was not kept with this run, so its sections are shown as they read now.">draft as it reads now</span>}
      <a className="link-btn rs-replay-leave" href={href({ page: "run", runId })}>
        Leave the replay
      </a>
    </div>
  );
}

function Player({ timeline, view, runId }: { timeline: Timeline; view: RunView; runId: string }) {
  const player = useMemo(() => makePlayer(timeline, view), [timeline, view]);
  const [t, setT] = useState(0);
  const [playing, setPlaying] = useState(true);
  const [speed, setSpeed] = useState(1);
  const at = useRef(0);
  const date = shortDate(timeline.started);

  const seek = useCallback(
    (to: number) => {
      at.current = Math.max(0, Math.min(player.duration, to));
      player.seek(at.current);
      setT(at.current);
    },
    [player],
  );

  useEffect(() => {
    if (!playing) return;
    let last = performance.now();
    const id = setInterval(() => {
      const now = performance.now();
      const next = at.current + ((now - last) / 1000) * speed;
      last = now;
      if (next >= player.duration) {
        seek(player.duration);
        setPlaying(false);
        announce("End of the replay. The draft is ready; open the report when you want it.");
        return;
      }
      seek(next);
    }, 100);
    return () => clearInterval(id);
  }, [playing, speed, player, seek]);

  useEffect(() => {
    document.title = `Replay · ${view.draft?.title ?? view.status.request} · TraceBright`;
  }, [view]);

  const onPlay = () => {
    if (!playing && at.current >= player.duration) seek(0);
    setPlaying((p) => !p);
  };
  const onRestart = () => {
    seek(0);
    setPlaying(true);
  };
  const now = useCallback(() => at.current, []);
  if (!legacyStage()) {
    return (
      <>
        <BarMid>
          <BarControls t={t} duration={player.duration} playing={playing} speed={speed} runId={runId} ownDraft={player.ownDraft} onPlay={onPlay} onSeek={(to) => seek(to)} onSpeed={setSpeed} onRestart={onRestart} />
        </BarMid>
        <main id="main" tabIndex={-1} className="stage-main">
          <RunShow store={player.store} runId={runId} onOpenReport={() => navigate({ page: "run", runId })} replay={{ date, speed, now }} />
        </main>
      </>
    );
  }
  return (
    <>
      <BarMid>
        <span className="state is-replay">
          <Icon name="restart" />
          Replay of the run from {date}, {speed}x
        </span>
      </BarMid>
      <main id="main" tabIndex={-1} className="stage-main">
        <Stage
          store={player.store}
          runId={runId}
          onOpenReport={() => navigate({ page: "run", runId })}
          replay={{
            date,
            speed,
            controls: (
              <Controls
                t={t}
                duration={player.duration}
                playing={playing}
                speed={speed}
                date={date}
                runId={runId}
                ownDraft={player.ownDraft}
                onPlay={() => {
                  if (!playing && at.current >= player.duration) seek(0);
                  setPlaying((p) => !p);
                }}
                onSeek={(to) => seek(to)}
                onSpeed={setSpeed}
                onRestart={() => {
                  seek(0);
                  setPlaying(true);
                }}
              />
            ),
          }}
        />
      </main>
    </>
  );
}

export function ReplayDesk({ runId }: { runId: string }) {
  const client = useClient();
  // The run's end as the page kept it, else asked for (and kept once it is finished); the timeline never changes.
  const data = useAsync(async () => {
    const kept = keptRun(client, runId);
    const [timeline, view] = await Promise.all([
      loadTimeline(client, runId),
      kept ? Promise.resolve(kept) : client.getRun(runId).then((v) => (keepRun(client, v), v)),
    ]);
    return { timeline, view };
  }, [client, runId]);
  if (data.data?.timeline && data.data.view.draft) return <Player timeline={data.data.timeline} view={data.data.view} runId={runId} />;
  const missing = !data.loading && (data.error || !data.data?.timeline || !data.data.view.draft);
  return (
    <Frame
      mode="ended"
      railLabel="Drafts"
      rail={
        <a className="rail-back" href={href({ page: "run", runId })}>
          <Icon name="back" />
          Back to the draft
        </a>
      }
      sheet={
        <div className="sheet">
          {missing ? (
            <div className="missing">
              <h1 className="doc-title">This run cannot be replayed</h1>
              <p>{data.error?.message ?? "This run has no timeline, so it cannot be played back. Runs made before this was recorded have none."}</p>
              <a className="btn btn-primary" href={href({ page: "run", runId })}>
                Open the draft
              </a>
            </div>
          ) : (
            <div aria-busy="true" aria-label="Loading the replay">
              <span className="skel skel-line" />
              <span className="skel skel-title" />
            </div>
          )}
        </div>
      }
      lightLabel="The replay"
      light={null}
    />
  );
}
