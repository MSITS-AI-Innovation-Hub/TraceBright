// A run: watched while it works, then reviewed. The same surface throughout; the sheet fills in place.
import { lazy, Suspense, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useClient } from "../api/context";
import type { Block as BlockData, Draft, RunStatus, RunSummary, RunView } from "../api/types";
import { cacheOf } from "../lib/cache";
import { afterStart, keys, startedRow } from "../lib/reads";
import { clockTime, friendlyDates } from "../api/messages";
import { madeLabel } from "../lib/madeWith";
import { againInput, useOutside } from "../lib/modes";
import { BarMid } from "../components/BarSlots";
import { Frame } from "../components/Frame";
import { Icon } from "../components/Icon";
import { useLiveRun, type LiveRun } from "../hooks/useLiveRun";
import { allBlocks, chipLabel, places } from "../lib/draft";
import { href, navigate } from "../lib/router";
import { loadSection } from "../lib/sections";
import { shallowEqual, useStore, type Store } from "../lib/store";
import { TEMPLATE } from "../lib/template";
import { announce } from "../lib/toast";
import { moveTo, moveToRoute, settleMove } from "../lib/move";
import type { BlockActions } from "./Block";
import { jumpToSection, Outline, prefersReduced, revealBlock, useCurrentSection } from "./Outline";
import { land } from "../lib/flight";
import { classicDeskNow, loadReviewDesk, quotesDeskNow } from "./lazy";
import { useClassicView } from "../lib/reportView";
import { Stage } from "./stage/Stage";
import { legacyStage } from "./show/legacy";
import { RunShow } from "./show/RunShow";
import { Sections } from "./Sheet";
import { LiveLight } from "./light/Live";
import { SourceView, StepView, type Use } from "./light/SourceView";

type Phase = "loading" | "missing" | "watch" | "ended" | "review";

function phaseOf(s: LiveRun): Phase {
  if (s.error) return "missing";
  if (!s.view) return "loading";
  const state = s.view.status.state;
  if (state === "failed") return "ended";
  if ((state === "ready" || state === "finalized") && s.view.draft) return "review";
  return "watch";
}

/** Sections written and checked: as the status says, or for runs saved before it said, as the draft holds. */
export function readyOf(view: RunView | null): number[] {
  if (!view) return [];
  if (view.status.sections_ready) return view.status.sections_ready;
  return view.draft?.sections.map((s) => s.number) ?? [];
}

const ReviewDesk = lazy(classicDeskNow);
const QuotesDesk = lazy(quotesDeskNow);

type Mode = "stage" | "reading" | "report";

export function RunDesk({ runId, finished = false }: { runId: string; finished?: boolean }) {
  const { store, replace } = useLiveRun(runId);
  const classic = useClassicView();
  // While a draft is being made, fetch the review screen's code so the report opens at once.
  useEffect(() => void loadReviewDesk(), []);
  const phase = useStore(store, phaseOf, Object.is);
  const revision = useStore(store, (s) => s.revision ?? 0, Object.is);
  const client = useClient();
  // Where the drafts list last said this draft stands, before its own answer comes.
  const expected = useMemo(() => cacheOf(client).value<RunSummary[]>(keys.runs())?.find((r) => r.run_id === runId)?.state ?? null, [client, runId]);
  const seen = useRef<Phase>(phase);
  // A draft opened finished goes straight to the report; one watched while it was made stays on the stage,
  // which waits with "Open the report". Nothing changes screen by itself.
  const [mode, setMode] = useState<Mode | null>(finished ? "stage" : null);
  if (mode === null && phase !== "loading" && phase !== "missing") setMode(phase === "review" ? "report" : "stage");
  // The address says which: #/runs/id/made is the finished stage, #/runs/id the report once there is one.
  const lastFinished = useRef(finished);
  useLayoutEffect(() => {
    if (lastFinished.current === finished) return;
    lastFinished.current = finished;
    setMode(finished || phaseOf(store.get()) !== "review" ? "stage" : "report");
  }, [finished, store]);
  useLayoutEffect(() => settleMove(), [mode]);
  // The report's summary sets in when it is opened from the stage the draft was watched on.
  const watched = useRef(false);
  if (mode === "stage" || mode === "reading") watched.current = true;

  useEffect(() => {
    const before = seen.current;
    seen.current = phase;
    if (before === "watch" && phase === "review") {
      const status = store.get().view!.status;
      announce(`The draft is ready. ${status.citations_verified} of ${status.citations_checked} quotes found word for word. Open the report when you are ready.`);
    }
    if (before === "watch" && phase === "ended") announce("TraceBright could not finish this draft.");
  }, [phase, store]);

  const title = useStore(store, (s) => s.view?.draft?.title ?? s.view?.status.request ?? null, Object.is);
  useEffect(() => {
    document.title = `${title ?? "Draft"} · TraceBright`;
  }, [title]);

  const openReport = useCallback(async () => {
    await loadReviewDesk();
    if (finished) moveToRoute({ page: "run", runId });
    else moveTo(() => setMode("report"));
  }, [finished, runId]);
  const read = useCallback(() => moveTo(() => setMode("reading")), []);
  const backToMap = useCallback(() => moveTo(() => setMode("stage")), []);

  if (phase === "missing") return <MissingDesk message={store.get().error!} />;
  // A finished draft the page has not kept yet: the report's frame while it comes, never the run screen.
  if (phase === "loading" && !finished && (expected === "ready" || expected === "finalized")) return <ReportWaiting />;
  if (mode === "report" && phase === "review") {
    const Desk = classic ? ReviewDesk : QuotesDesk;
    // A draft shown from the page's own copy starts again if the server's answer differs from it.
    return (
      <Suspense fallback={<ReportWaiting />}>
        <Desk key={revision} store={store} runId={runId} onReplace={replace} arriving={watched.current} />
      </Suspense>
    );
  }
  if (mode === "reading") return <WatchDesk store={store} runId={runId} ended={phase === "ended"} onBackToMap={backToMap} onOpenReport={phase === "review" ? openReport : undefined} />;
  return (
    <>
      <BarMid>
        {phase === "ended" ? (
          <span className="state is-failed">
            <Icon name="fail" />
            Could not finish
          </span>
        ) : phase === "review" ? (
          <span className="state is-final">
            <Icon name="check" />
            Ready
          </span>
        ) : phase === "loading" ? null : (
          <span className="state is-live">
            <span className="live-dot" aria-hidden="true" />
            Drafting…
          </span>
        )}
      </BarMid>
      <main id="main" tabIndex={-1} className="stage-main">
        {legacyStage() ? <Stage store={store} runId={runId} onOpenReport={openReport} onRead={read} /> : <RunShow store={store} runId={runId} onOpenReport={openReport} onRead={read} />}
      </main>
    </>
  );
}

/** While the report's code arrives (rarely: it is fetched ahead): the report's frame, still. */
export function ReportWaiting() {
  return (
    <main id="main" tabIndex={-1} className="stage-main is-waiting" aria-busy="true" aria-label="Opening the report">
      <div className="report-waiting" aria-label="Loading">
        <span className="skel skel-line" />
        <span className="skel skel-title" />
        <span className="skel" />
        <span className="skel" />
        <span className="skel skel-short" />
      </div>
    </main>
  );
}

function MissingDesk({ message }: { message: string }) {
  return (
    <Frame
      mode="ended"
      railLabel="Drafts"
      rail={
        <a className="rail-back" href={href({ page: "drafts" })}>
          <Icon name="back" />
          All drafts
        </a>
      }
      sheet={
        <div className="sheet">
          <div className="missing">
            <h1 className="doc-title">This draft could not be opened</h1>
            <p>{message}</p>
            <p className="muted">Every draft is listed on the Drafts page.</p>
            <a className="btn btn-primary" href={href({ page: "drafts" })}>
              Go to Drafts
            </a>
          </div>
        </div>
      }
      lightLabel="Light table"
      light={null}
    />
  );
}

// The light table views a run can show, as well as its own default (the live run, or the summary).
export type LightView =
  | { kind: "home" }
  | { kind: "step"; blockId: string; index: number }
  | { kind: "section"; ref: string }
  | { kind: "source"; sourceId: string }
  | { kind: "decide"; flagId: string | null }
  | { kind: "finalize" }
  | { kind: "practice"; blockId: string };

/** Where each part sits, as staff read it: "Step 7.6", "Section 4, item 2". */
export function placeNames(draft: Draft | null): (blockId: string | null) => string | null {
  const named = draft ? places(draft) : new Map<string, string>();
  return (blockId) => (blockId ? (named.get(blockId) ?? null) : null);
}

/** Every citation of each section in a draft. */
export function usesOf(draft: Draft | null, where: (id: string) => string | null): (ref: string) => Use[] {
  const map = new Map<string, Use[]>();
  for (const b of draft ? allBlocks(draft) : []) {
    b.citations.forEach((citation, index) => {
      const list = map.get(citation.section_ref) ?? [];
      list.push({ blockId: b.block_id, index, citation, where: where(b.block_id) ?? "this part" });
      map.set(citation.section_ref, list);
    });
  }
  return (ref) => map.get(ref) ?? [];
}

export function LightNav({ label, onBack, right }: { label: string; onBack: () => void; right?: ReactNode }) {
  return (
    <div className="lt-nav">
      <button type="button" className="btn btn-sm btn-quiet" onClick={onBack}>
        <Icon name="back" />
        {label}
      </button>
      {right && <span className="lt-nav-r">{right}</span>}
    </div>
  );
}

/** What a part with no citations shows on the light table. */
export function NoCitations({ block, where, children }: { block: BlockData; where: string; children?: ReactNode }) {
  return (
    <section className="panel src-card is-empty" aria-label={where}>
      <p className="src-cite">{where}</p>
      <h2 className="src-title" tabIndex={-1}>
        {block.basis === "practice_lesson" ? "MDRS practice" : "No authority identified"}
      </h2>
      <p className="status-note">
        {block.basis === "practice_lesson"
          ? "This wording comes from an earlier staff edit. It is practice, not law, and has no citation."
          : "TraceBright found no source for this part. It may be fine as MDRS practice. Staff decide."}
      </p>
      {children}
    </section>
  );
}

/** Keeps what the reader is looking at still while sections fill in above it; follows new sections
 * until the reader scrolls on their own. */
function useFollow(wrap: React.RefObject<HTMLElement | null>, ready: number[]) {
  const follow = useRef(true);
  const [paused, setPaused] = useState(false);
  const anchor = useRef<{ el: Element; top: number } | null>(null);

  useEffect(() => {
    const el = wrap.current;
    if (!el) return;
    let frame = 0;
    const record = () => {
      frame = 0;
      const top = el.getBoundingClientRect().top;
      const candidates = el.querySelectorAll(".sheet-head, .sec, .blk");
      for (const c of candidates) {
        const r = c.getBoundingClientRect();
        if (r.bottom > top + 8) {
          anchor.current = { el: c, top: r.top - top };
          return;
        }
      }
    };
    const onScroll = () => {
      if (!frame) frame = requestAnimationFrame(record);
    };
    const stop = () => {
      if (follow.current) {
        follow.current = false;
        setPaused(true);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (["PageDown", "PageUp", "ArrowDown", "ArrowUp", " ", "Home", "End"].includes(e.key)) stop();
    };
    record();
    el.addEventListener("scroll", onScroll, { passive: true });
    el.addEventListener("wheel", stop, { passive: true });
    el.addEventListener("touchmove", stop, { passive: true });
    el.addEventListener("keydown", onKey);
    return () => {
      cancelAnimationFrame(frame);
      el.removeEventListener("scroll", onScroll);
      el.removeEventListener("wheel", stop);
      el.removeEventListener("touchmove", stop);
      el.removeEventListener("keydown", onKey);
    };
  }, [wrap]);

  // Only sections that arrive while the page watches are followed; those already written when it opened are not.
  const seen = useRef<number | null>(null);
  const key = ready.join(",");
  useLayoutEffect(() => {
    const el = wrap.current;
    if (seen.current === null) {
      seen.current = ready.length;
      return;
    }
    if (ready.length < seen.current) seen.current = ready.length;
    if (!el || ready.length <= seen.current) return;
    seen.current = ready.length;
    if (follow.current) {
      const last = document.getElementById(`sec-${ready[ready.length - 1]}`);
      if (!last) return;
      const top = last.getBoundingClientRect().top - el.getBoundingClientRect().top + el.scrollTop - 72;
      el.scrollTo({ top: Math.max(0, top), behavior: prefersReduced() ? "auto" : "smooth" });
      return;
    }
    const a = anchor.current;
    if (a && a.el.isConnected) {
      const now = a.el.getBoundingClientRect().top - el.getBoundingClientRect().top;
      if (Math.abs(now - a.top) > 0.5) el.scrollTop += now - a.top;
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, wrap]);

  const resume = useCallback(() => {
    follow.current = true;
    setPaused(false);
    const el = wrap.current;
    const last = ready.length ? document.getElementById(`sec-${ready[ready.length - 1]}`) : null;
    if (el && last) {
      const top = last.getBoundingClientRect().top - el.getBoundingClientRect().top + el.scrollTop - 72;
      el.scrollTo({ top: Math.max(0, top), behavior: prefersReduced() ? "auto" : "smooth" });
    }
  }, [ready, wrap]);

  return { paused: paused && ready.length > 0, resume };
}

interface Head {
  request: string;
  state: RunStatus["state"] | null;
  started: string | null;
  /** "Expert · Models: Sonnet 5.5, Haiku 5.5", said once (lib/madeWith). */
  made: string;
  mode: string | null;
  error: string | null;
  saved: string | null;
  next: string | null;
}

function headOf(s: LiveRun): Head {
  const st = s.view?.status;
  return {
    request: st?.request ?? "",
    state: st?.state ?? null,
    started: st?.started ?? null,
    made: st ? madeLabel(s.view?.draft ?? null, st) : "",
    mode: st?.mode ?? st?.usage?.mode ?? null,
    error: st?.error?.message ?? null,
    saved: st?.error?.saved ?? null,
    next: st?.error?.next_step ?? null,
  };
}

function Failure({ head }: { head: Head }) {
  const client = useClient();
  const choice = useOutside().allowed;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function again() {
    setBusy(true);
    setError("");
    try {
      const input = againInput({ request: head.request, mode: head.mode });
      const { run_id } = await client.startRun(input);
      afterStart(client, startedRow(run_id, input));
      navigate({ page: "run", runId: run_id });
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }
  return (
    <div className="failure" role="alert">
      <h2 className="failure-h">
        <Icon name="fail" />
        TraceBright could not finish this draft.
      </h2>
      <p>{friendlyDates(head.error ?? "")}</p>
      {(head.saved || head.next) && (
        <dl>
          {head.saved && (
            <div>
              <dt>What was saved</dt>
              <dd>{head.saved}</dd>
            </div>
          )}
          {head.next && (
            <div>
              <dt>What to do next</dt>
              <dd>{head.next}</dd>
            </div>
          )}
        </dl>
      )}
      {error && <p className="field-error">{error}</p>}
      <p className="fail-row">
        <button type="button" className="btn btn-primary" onClick={again} aria-busy={busy || undefined}>
          {busy ? "Starting…" : "Try again"}
        </button>
        <a className="btn btn-quiet" href={href({ page: "home" })}>
          Start a different request
        </a>
        {choice && <a href={href({ page: "settings" })}>Settings</a>}
      </p>
    </div>
  );
}

const NO_MAP = new Map<string, string>();
const NO_TEXT = new Map<string, string>();

/** Reading what is written so far, read-only, while the run works; the map stays the default. */
export function WatchDesk({ store, runId, ended, onBackToMap, onOpenReport }: { store: Store<LiveRun>; runId: string; ended: boolean; onBackToMap?: () => void; onOpenReport?: () => void }) {
  const client = useClient();
  const head = useStore(store, headOf, shallowEqual);
  const draft = useStore(store, (s) => s.view?.draft ?? null, Object.is);
  const ready = useStore(store, (s) => readyOf(s.view), shallowEqual);
  const loading = useStore(store, (s) => s.view === null, Object.is);
  // Sections already written when the page opened are shown still; those that land while it watches set in.
  const firstSeen = useRef<Set<number> | null>(null);
  if (firstSeen.current === null && !loading) firstSeen.current = new Set(ready);
  if (firstSeen.current && ready.length < firstSeen.current.size) firstSeen.current = new Set(ready);
  const landing = useMemo(() => new Set(ready.filter((n) => !firstSeen.current?.has(n))), [ready]);
  const flagCount = draft?.flags.length ?? 0;
  const staffSoFar = useMemo(
    () => <p className="staff-lede">{flagCount} items for staff so far. The list is complete when the draft is ready.</p>,
    [flagCount],
  );
  const wrap = useRef<HTMLElement | null>(null);
  const [light, setLight] = useState<LightView>({ kind: "home" });
  const here = useCurrentSection(wrap, ready.length > 0);
  const { paused, resume } = useFollow(wrap, ready);
  const where = useMemo(() => placeNames(draft), [draft]);
  const uses = useMemo(() => usesOf(draft, where), [draft, where]);

  // Announce each section as it arrives, for those who cannot see it fill.
  const told = useRef(ready.length);
  useEffect(() => {
    if (ready.length > told.current) {
      const n = ready[ready.length - 1];
      announce(`Section ${n}, ${TEMPLATE[n - 1]}, is written and checked.`);
    }
    told.current = ready.length;
  }, [ready]);

  const actions = useMemo<BlockActions>(
    () => ({
      select: (blockId) => setLight({ kind: "step", blockId, index: 0 }),
      openCitation: (blockId, index) =>
        setLight((l) => (l.kind === "step" && l.blockId === blockId && l.index === index ? { kind: "home" } : { kind: "step", blockId, index })),
      peekCitation: (c) => void loadSection(client, c.section_ref, runId),
      openPractice: (blockId) => setLight({ kind: "step", blockId, index: 0 }),
      openFlag: () => {},
      edit: () => {},
      changeText: () => {},
      finishText: () => {},
      addAfter: () => {},
      remove: () => {},
      restore: () => {},
    }),
    [client, runId],
  );

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && light.kind !== "home" && !(e.target as HTMLElement).closest?.("textarea, input")) setLight({ kind: "home" });
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [light.kind]);

  const selected = light.kind === "step" ? { blockId: light.blockId, index: light.index } : null;
  const sheetState = useMemo(() => ({ selected, traced: null, editing: null, filter: "all" as const }), [selected?.blockId, selected?.index]); // eslint-disable-line react-hooks/exhaustive-deps
  const labelOf = (ref: string) => {
    const u = uses(ref)[0];
    return u ? chipLabel(u.citation) : ref.split("#")[1] ?? ref;
  };
  const openRef = (ref: string) => setLight({ kind: "section", ref });
  const block = light.kind === "step" && draft ? allBlocks(draft).find((b) => b.block_id === light.blockId) : undefined;
  const n = ready.length;

  let lightBody: ReactNode;
  if (light.kind === "step" && block) {
    const label = where(block.block_id) ?? "This part";
    lightBody = (
      <>
        <LightNav label="Back to the run" onBack={() => setLight({ kind: "home" })} />
        <StepView
          block={block}
          label={label}
          index={light.index}
          runId={runId}
          uses={uses}
          qualifiers={NO_MAP}
          onPick={(index) => setLight({ kind: "step", blockId: block.block_id, index })}
          onGoTo={(id) => revealBlock(wrap.current, id)}
          empty={<NoCitations block={block} where={label} />}
        />
      </>
    );
  } else if (light.kind === "section") {
    lightBody = (
      <>
        <LightNav label="Back to the run" onBack={() => setLight({ kind: "home" })} />
        <SourceView sectionRef={light.ref} runId={runId} uses={uses(light.ref)} focus={null} onGoTo={(id) => revealBlock(wrap.current, id)} />
      </>
    );
  } else {
    lightBody = <LiveLight store={store} onOpen={openRef} labelOf={labelOf} />;
  }

  return (
    <>
      <BarMid>
        {onOpenReport ? (
          <span className="state is-final">
            <Icon name="check" />
            Ready
          </span>
        ) : ended ? (
          <span className="state is-failed">
            <Icon name="fail" />
            Could not finish
          </span>
        ) : (
          <span className="state is-live">
            <span className="live-dot" aria-hidden="true" />
            Drafting…
          </span>
        )}
      </BarMid>
      <Frame
        mode={ended ? "ended" : "watch"}
        scrollKey={runId}
        sheetRef={wrap}
        railLabel="Sections"
        rail={<Outline ready={ready} here={here} onJump={(k) => jumpToSection(wrap.current, k)} />}
        sheet={
          <>
            <div className="sheet">
              <header className="sheet-head">
                {onBackToMap && (
                  <p className="reading-bar">
                    <button type="button" className="btn btn-sm btn-quiet" onClick={onBackToMap}>
                      <Icon name="back" />
                      Back to the map
                    </button>
                    {onOpenReport && (
                      <button type="button" className="btn btn-sm btn-primary" onClick={onOpenReport}>
                        The draft is ready: open the report
                      </button>
                    )}
                  </p>
                )}
                <p className={`stamp${ended ? " is-failed" : ""}`}>
                  <b>{ended ? "Stopped" : onOpenReport ? "Ready" : "Drafting"}</b>
                  <span>{ended ? "Could not finish" : onOpenReport ? "Read only here; the report is where you review it" : "Read only until it is ready"}</span>
                </p>
                {head.request ? (
                  <p className="epigraph" ref={(el) => land(el, `“${head.request}”`)}>
                    “{head.request}”
                  </p>
                ) : (
                  <span className="skel skel-line" />
                )}
                {draft?.title ? (
                  <h1 className="doc-title">{draft.title}</h1>
                ) : ended ? (
                  <h1 className="visually-hidden">{head.request || "A draft that could not finish"}</h1>
                ) : (
                  <h1 className="doc-title is-pending">
                    <span className="visually-hidden">The title arrives with section 1</span>
                    <span className="skel skel-title" aria-hidden="true" />
                  </h1>
                )}
                <p className="doc-meta">
                  {head.started ? `Started ${clockTime(head.started)}` : "Starting"}
                  {head.made ? ` · ${head.made}` : ""}
                </p>
                {ended ? (
                  <Failure head={head} />
                ) : (
                  <p className="live-line">{loading ? "Opening the draft…" : `${n} of 12 sections written and checked`}</p>
                )}
              </header>
              <Sections
                draft={draft}
                ready={ready}
                live={!ended}
                readOnly
                finalized={false}
                state={sheetState}
                qualifiers={NO_MAP}
                lessonDates={NO_MAP as Map<string, string | null>}
                rechecked={NO_TEXT}
                originalText={NO_TEXT}
                actions={actions}
                landing={landing}
                staffSection={staffSoFar}
              />
            </div>
            {paused && !ended && (
              <div className="follow">
                <button type="button" className="btn btn-sm" onClick={resume}>
                  Follow new sections
                </button>
              </div>
            )}
          </>
        }
        lightLabel="The run"
        light={lightBody}
      />
    </>
  );
}
