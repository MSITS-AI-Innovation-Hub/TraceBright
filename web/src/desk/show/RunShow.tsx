// The run screen: what a person watches while a draft is made, and what stays on screen when it is ready. Models
// work on both sides and code stands in the middle: the library and its researchers on the left, the draft and
// its 12 sections on the right, and between them the check, where a quote counts only once code has found it
// word for word. Live and replay share it: every part is drawn from the status, the events seen so far, the draft
// and the moment shown. Every part has its place from the start, so nothing moves as the run goes on: three boxes
// of one height, one a column, each with its heading and one or two quiet boxes inside, and under them the clock.
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useClient } from "../../api/context";
import { friendlyDates } from "../../api/messages";
import type { Activity, Draft, LibrarySource, RunStatus } from "../../api/types";
import type { LiveRun } from "../../hooks/useLiveRun";
import { madeLabel } from "../../lib/madeWith";
import { keptLibrary, sharedLibrary } from "../../lib/models";
import { afterStart, startedRow } from "../../lib/reads";
import { againInput, costShort, useModeNames, useOutside } from "../../lib/modes";
import { href, navigate } from "../../lib/router";
import { useStore, type Store } from "../../lib/store";
import { loadTimeline } from "../../lib/timelines";
import { STATUS_WORDS } from "../light/Strips";
import { cardAt, citedIn, programme, type CardItem, type Cited } from "./card";
import { LibraryBlock } from "./LibraryBlock";
import { libraryRows } from "./library";
import {
  caption,
  draftLine,
  emptyJournal,
  endOf,
  mmss,
  phaseOf,
  pointOf,
  prune,
  record,
  researcherRows,
  researchersHead,
  rowForm,
  searchLine,
  secs,
  sectionsWords,
  sectionViews,
  strip,
  tallies,
  topicOf,
  type Journal,
  type Phase,
  type Row,
  type SectionView,
  type Seen,
  type Strip,
  type Tallies,
} from "./model";
import { allot, pack } from "./pack";
import { prefersStill, useMoment, useSize } from "./time";

export interface ShowReplay {
  /** The run's date, as the replay names it. */
  date: string;
  speed: number;
  /** The replay's playhead, in seconds from the start of the run. */
  now: () => number;
}

interface Props {
  store: Store<LiveRun>;
  runId: string;
  replay?: ShowReplay;
  onOpenReport: () => void;
  /** Open what was written, read-only: offered when a draft stopped after sections were written. */
  onRead?: () => void;
}

const TICK = (
  <svg viewBox="0 0 10 10" aria-hidden="true" className="rs-tick">
    <path d="M1.5 5.4l2.3 2.3 4.7-5.2" fill="none" stroke="currentColor" strokeWidth="1.7" />
  </svg>
);
const TRI = (
  <svg viewBox="0 0 10 10" aria-hidden="true" className="rs-tri">
    <path d="M5 1l4.4 8H.6z" fill="currentColor" />
  </svg>
);

/** A researcher's row: two lines, 32 px when there is room and never under 28; one line, 18 px. */
const ROW_FULL = 32;
const ROW_TIGHT = 28;
const ROW_COMPACT = 18;

/** What a finished run opened here did, event by event, from its saved timeline when it has one. */
function useFinishedHistory(runId: string, on: boolean): Activity[] | null {
  const client = useClient();
  const [history, setHistory] = useState<Activity[] | null>(null);
  useEffect(() => {
    if (!on) return;
    let live = true;
    loadTimeline(client, runId).then((t) => live && t && setHistory(t.activity));
    return () => {
      live = false;
    };
  }, [client, runId, on]);
  return history;
}

function useLibrary(): LibrarySource[] | null {
  const client = useClient();
  const [library, setLibrary] = useState<LibrarySource[] | null>(() => keptLibrary(client)?.sources ?? null);
  useEffect(() => {
    let live = true;
    sharedLibrary(client)
      .then((l) => live && setLibrary(l.sources))
      .catch(() => live && setLibrary([]));
    return () => {
      live = false;
    };
  }, [client]);
  return library;
}

export function RunShow({ store, runId, replay, onOpenReport, onRead }: Props) {
  useModeNames();
  const view = useStore(store, (s) => s.view, Object.is);
  const history = useStore(store, (s) => s.history ?? null, Object.is);
  const status = view?.status ?? null;
  const draft = view?.draft ?? null;
  const [still] = useState(prefersStill);
  const phase: Phase = status ? phaseOf(status) : "queued";
  const finished = phase === "ready" || phase === "stopped";

  // The moment shown: live, the time since the run started (by the server's clock as far as the page can tell);
  // in a replay, its playhead; once it is over, when it ended.
  const skew = useRef(0);
  if (status && !replay) skew.current = Math.max(skew.current, Date.parse(status.updated) - Date.now());
  const startedMs = status ? Date.parse(status.started) : 0;
  const end = status ? endOf(status) : null;
  const now = useCallback(() => {
    if (replay) return replay.now();
    if (finished && end !== null) return end;
    return status ? Math.max(0, (Date.now() + skew.current - startedMs) / 1000) : 0;
  }, [replay, finished, end, status, startedMs]);
  const T = useMoment(now, Boolean(status) && (Boolean(replay) || !finished), still);

  // What the page has seen so far.
  const finalHistory = useFinishedHistory(runId, finished && !replay);
  const journal = useRef<Journal>(emptyJournal());
  const opened = useRef(false);
  const lastT = useRef(0);
  if (status) {
    let j = journal.current;
    if (replay && T < lastT.current - 0.25) j = prune(j, T);
    j = record(j, status, history ?? finalHistory, T, !opened.current);
    opened.current = true;
    journal.current = j;
    lastT.current = T;
  }
  const j = journal.current;

  const library = useLibrary();
  const unknown = (status?.sources ?? []).map((s) => s.source_id).join("|");
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const libRows = useMemo(() => libraryRows(library, status), [library, unknown]);

  const ready = status?.sections_ready ?? draft?.sections.map((s) => s.number) ?? [];
  const readyKey = ready.join(",");
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const cited = useMemo(() => citedIn(draft, ready), [draft, readyKey]);
  const items = useMemo(() => programme(j), [j]);
  const item: CardItem | null = status && !finished ? cardAt(items, j, T, still, cited) : null;
  const focus = item && (item.kind === "hand" || item.kind === "reel") ? item.f : item && item.kind === "land" ? landQuote(item, draft) : null;

  const t = status ? tallies(status, draft, j) : null;
  const sections = status ? sectionViews(status, draft, phase, T) : [];

  return (
    <div className={`run-show is-${phase}${still ? " is-still" : ""}${replay ? " is-replay" : ""}`} data-phase={phase}>
      <Head status={status} draft={draft} replay={replay} />
      <section className="rs-left rs-col" aria-labelledby="rs-lib-h" data-pin="left">
        <Library rows={libRows} library={library} status={status} phase={phase} T={T} j={j} focus={focus?.a.section_ref ?? null} still={still} />
        <Work status={status} j={j} T={T} focus={item && (item.kind === "hand" || item.kind === "reel") ? item.f : null} />
      </section>
      <section className="rs-mid rs-col" aria-labelledby="rs-mid-h" data-pin="mid">
        <h2 className="rs-hd" id="rs-mid-h">
          <b>Checked by code</b>
          <span>word for word, against the source</span>
        </h2>
        <TallyRow t={t} written={sections.filter((x) => x.state === "ready").length} />
        <div className={`rs-card rs-in${finished ? " is-end" : ""}`} data-pin="card">
          {phase === "ready" && status ? (
            <ReadyCard status={status} draft={draft} t={t!} live={!replay} onOpenReport={onOpenReport} />
          ) : phase === "stopped" && status ? (
            <StoppedCard status={status} sections={sections} onRead={!replay && draft?.sections.length ? onRead : undefined} />
          ) : item && status ? (
            <CardBody key={item.id} item={item} status={status} draft={draft} still={still} cited={cited} j={j} />
          ) : null}
        </div>
      </section>
      <section className="rs-right rs-col" aria-labelledby="rs-draft-h" data-pin="right">
        <DraftPage phase={phase} draft={draft} sections={sections} ring={focus ? cited(focus) : null} onOpenReport={phase === "ready" ? onOpenReport : undefined} />
      </section>
      <TimeStrip status={status} phase={phase} T={T} t={t} />
      <Traces item={item} cited={cited} status={status} />
      <p className="visually-hidden" aria-live="polite">
        {status && t ? `${caption(phase, status, t).a}. ${sections.filter((s) => s.state === "ready").length} of 12 sections written and checked.` : ""}
      </p>
    </div>
  );
}

/** The quote a group of sections shows when it lands: the first of their citations the page saw found. */
function landQuote(item: Extract<CardItem, { kind: "land" }>, draft: Draft | null): Seen | null {
  for (const n of item.sections) {
    const s = draft?.sections.find((x) => x.number === n);
    for (const b of s?.blocks ?? []) {
      const c = b.citations.find((x) => x.check === "verified" && x.quote);
      if (c) {
        const a: Activity = { time: "", kind: "finding", who: "", text: "", section_ref: c.section_ref, citation: c.label, quote: c.quote };
        return { key: `land-${n}-${b.block_id}`, a, t: item.show, seen: item.show };
      }
    }
  }
  return null;
}

// ---------------------------------------------------------------- the line along the top

function Head({ status, draft, replay }: { status: RunStatus | null; draft: Draft | null; replay?: ShowReplay }) {
  const made = status ? madeLabel(draft, status) : "";
  return (
    <header className="rs-top" data-pin="top">
      <div className="rs-req">
        <span className="rs-lbl" aria-hidden="true">
          Request
        </span>
        {status ? (
          <h1 className="epigraph rs-req-t" title={status.request}>
            “{status.request}”
          </h1>
        ) : (
          <span className="skel skel-line" />
        )}
      </div>
      {replay && (
        <span className="rs-chip is-replay">
          Replay · {replay.date} · {replay.speed}x
        </span>
      )}
      {made && <span className="rs-chip">{made}</span>}
    </header>
  );
}

// ---------------------------------------------------------------- the left: the library and its readers

function Library({ rows, library, status, phase, T, j, focus, still }: { rows: ReturnType<typeof libraryRows>; library: LibrarySource[] | null; status: RunStatus | null; phase: Phase; T: number; j: Journal; focus: string | null; still: boolean }) {
  const holder = useRef<HTMLDivElement>(null);
  const size = useSize(holder);
  const sources = library ? rows.length : null;
  const total = library ? rows.reduce((n, r) => n + r.sections, 0) : null;
  const searchStage = status?.stages?.find((s) => s.name === "search");
  const sweepFrom = useRef<number | null>(null);
  if (searchStage?.state === "working" && sweepFrom.current === null) sweepFrom.current = T;
  const reading = Boolean(status?.researchers.some((r) => r.state === "working" && !r.findings && !j.events.some((e) => e.a.kind === "finding" && e.a.who === r.angle)));
  const read = status?.sources?.reduce((n, s) => n + s.read.length, 0) ?? 0;
  const lit = status?.sources?.reduce((n, s) => n + s.found.length, 0) ?? 0;
  const legend = phase !== "queued" && phase !== "search" && phase !== "plan";
  return (
    <>
      <h2 className="rs-hd" id="rs-lib-h">
        <b>Library</b>
        <span>{sources !== null && total !== null && sources > 0 ? `${sources} sources · ${total.toLocaleString("en-US")} sections` : ""}</span>
        <span className={`rs-legend${legend ? "" : " is-off"}`} aria-hidden="true">
          <span>
            <i className="k-read" />
            read
          </span>
          <span>
            <i className="k-found" />
            found
          </span>
        </span>
      </h2>
      <div className="rs-lib rs-in" data-pin="library">
        <div className="rs-lib-box" ref={holder} role="img" aria-label={`The library, each section a mark: ${read} read, ${lit} with a quote found.`}>
          {size.width > 0 && !isDomTest() && (
            <LibraryBlock rows={rows} status={status} phase={phase} T={T} sweepFrom={sweepFrom.current} focus={focus} reading={reading} still={still} width={Math.floor(size.width)} height={Math.floor(size.height)} />
          )}
        </div>
      </div>
    </>
  );
}

/** Tests run in a page with no drawing; the block is left out there. */
const isDomTest = () => typeof navigator !== "undefined" && /jsdom/i.test(navigator.userAgent);

function Work({ status, j, T, focus }: { status: RunStatus | null; j: Journal; T: number; focus: Seen | null }) {
  const area = useRef<HTMLDivElement>(null);
  const size = useSize(area);
  // Until the space is measured (and where nothing is laid out, as in tests), the space of seven full rows.
  const width = size.width || 380;
  const height = size.height || 7 * ROW_FULL;
  const head = status && status.researchers.length ? researchersHead(status) : null;
  const line = status && !head ? searchLine(status, j) : null;
  const full = Math.max(1, Math.floor(height / ROW_TIGHT));
  const compact = Math.max(1, Math.floor(height / ROW_COMPACT));
  const form = status && head ? rowForm(status, full, compact) : null;
  const rows = status && form ? researcherRows(status, j, T, form.byTopic) : [];
  const shown = form ? rows.slice(0, form.shown) : [];
  const hidden = rows.length - shown.length;
  const focusRow = focus ? (form?.byTopic ? topicOf(focus.a.who) : focus.a.who) : null;
  const rowHeight = form?.form === "compact" ? ROW_COMPACT : Math.max(ROW_TIGHT, Math.min(ROW_FULL, Math.floor(height / Math.max(1, form?.shown ?? 1))));
  return (
    <div className="rs-work rs-in">
      <p className="rs-hd" data-pin="work-head">
        {head ? (
          <>
            <b>{head.title}</b>
            <span>{head.sub}</span>
            <span className="rs-sp" />
            <span>{head.read ?? ""}</span>
          </>
        ) : (
          <b className="rs-count">{line ?? ""}</b>
        )}
      </p>
      <div className={`rs-rows is-${form?.form ?? "none"}`} ref={area}>
        {shown.map((r) => (
          <ResearcherRow key={r.key} row={r} form={form!.form} height={rowHeight} focus={focusRow === r.key ? (focus?.a.section_ref ?? null) : null} width={width} />
        ))}
        {hidden > 0 && <p className="rs-more">and {hidden} more</p>}
      </div>
    </div>
  );
}

function RowStatus({ r }: { r: Row }) {
  if (r.state === "waiting") return <span className="rs-st">waiting</span>;
  if (r.state === "reading") return <span className="rs-st">reading {r.read}{r.since !== null ? ` · ${mmss(r.since)}` : ""}</span>;
  return (
    <span className="rs-st">
      {r.found > 0 && (
        <span className="rs-fk">
          {TICK}
          {r.found}
        </span>
      )}
      {r.refused !== null && r.refused > 0 && (
        <span className="rs-rk">
          {TRI}
          {r.refused} refused
        </span>
      )}
      {r.stopped > 0 && (
        <span className="rs-stop">
          <i className="rs-sq" />
          {r.parts > 1 ? `${r.stopped} stopped` : "stopped"}
        </span>
      )}
      {r.state === "handed" && r.since !== null ? <span>{mmss(r.since)}</span> : r.state === "done" && r.took !== null ? <span>{secs(r.took)}</span> : null}
    </span>
  );
}

function ResearcherRow({ row, form, height, focus, width }: { row: Row; form: string; height: number; focus: string | null; width: number }) {
  const n = row.tiles.length;
  const compact = form === "compact";
  const room = compact ? Math.max(60, width * 0.34) : width;
  const w = Math.max(3, Math.min(7, Math.floor(room / Math.max(1, n)) - 2));
  const fit = Math.floor(room / (w + 2));
  const tiles = row.tiles.slice(0, fit);
  return (
    <div className={`rs-row is-${row.state}`} style={{ height }} data-pin={`row-${row.key}`}>
      <p className="rs-r1">
        <span className="rs-nm" title={row.name}>
          {row.name}
          {row.parts > 1 && <small> · {row.parts} parts</small>}
        </span>
        {compact && <Tiles tiles={tiles} w={w} focus={focus} rowKey={row.key} />}
        <RowStatus r={row} />
      </p>
      {!compact && <Tiles tiles={tiles} w={w} focus={focus} rowKey={row.key} />}
    </div>
  );
}

function Tiles({ tiles, w, focus, rowKey }: { tiles: Row["tiles"]; w: number; focus: string | null; rowKey: string }) {
  return (
    <span className="rs-tiles" aria-hidden="true">
      {tiles.map((t) => (
        <i key={t.ref} className={`rs-tile${t.lit ? " is-lit" : ""}${focus === t.ref ? " is-ring" : ""}`} style={{ width: w }} data-tile={`${rowKey}|${t.ref}`} />
      ))}
    </span>
  );
}

// ---------------------------------------------------------------- the middle: two counts and the card

function TallyRow({ t, written }: { t: Tallies | null; written: number }) {
  const quotes = t?.quotes ?? 0;
  const cites = t?.citations ?? 0;
  const bad = t ? t.checked - t.citations : 0;
  return (
    <div className="rs-tallies rs-in" data-pin="tallies">
      <div className="rs-tally">
        <p className="rs-lb">Quotes from the sources</p>
        <p className={`rs-num${quotes ? "" : " is-zero"}`}>
          <span className="num">{quotes}</span>
          <small className="rs-found">
            {TICK}
            found
          </small>
        </p>
        <p className={`rs-sub${t?.refused ? " is-bad" : ""}`}>
          {!quotes ? (
            "none handed in yet"
          ) : t?.refused === null ? (
            "each one checked by code"
          ) : t?.refused ? (
            <>
              {TRI}
              {t.refused} refused by code
            </>
          ) : (
            "none refused by code"
          )}
        </p>
      </div>
      <div className="rs-tally">
        <p className="rs-lb">Citations in the draft</p>
        <p className={`rs-num${t?.checked ? "" : " is-zero"}`}>
          <span className="num">{cites}</span>
          <small className="rs-found">
            {TICK}
            found
          </small>
        </p>
        <p className={`rs-sub${bad > 0 ? " is-bad" : ""}`}>
          {!t?.checked ? (
            written ? "none cited yet" : "nothing written yet"
          ) : bad > 0 ? (
            <>
              {TRI}
              {bad} marked for staff
            </>
          ) : (
            `all ${t.checked} checked`
          )}
        </p>
      </div>
    </div>
  );
}

const sourceStatus = (status: RunStatus, sourceId: string | null | undefined) => {
  const s = status.sources?.find((x) => x.source_id === sourceId);
  return s ? STATUS_WORDS[s.status]?.toLowerCase() ?? null : null;
};

function Quote({ f, status, size, pass, still }: { f: Seen; status: RunStatus; size?: "small"; pass: boolean; still: boolean }) {
  const words = (f.a.quote ?? "").split(/\s+/).filter(Boolean);
  const where = sourceStatus(status, f.a.source_id ?? f.a.section_ref?.split("#")[0]);
  const moving = pass && !still;
  return (
    <>
      <p className="rs-cite" data-cite="">
        <b>{f.a.citation ?? ""}</b>
        {where && <i>{where}</i>}
      </p>
      <blockquote className={`rs-q${size ? ` is-${size}` : ""}${moving ? " is-pass" : ""}`} style={{ ["--step" as string]: `${0.55 / Math.max(1, words.length)}s` }}>
        {words.map((w, i) => (
          <span key={i} className="w" style={{ ["--i" as string]: i }}>
            {w}
            {i < words.length - 1 ? " " : ""}
          </span>
        ))}
      </blockquote>
    </>
  );
}

const FOUND = (
  <span className="rs-mark">
    {TICK}
    Found word for word
  </span>
);

function CardBody({ item, status, draft, still, cited, j }: { item: CardItem; status: RunStatus; draft: Draft | null; still: boolean; cited: (f: Seen) => Cited | null; j: Journal }) {
  if (item.kind === "request") {
    return (
      <div className="rs-cb is-request">
        <p className="rs-ctx">
          <span>Request received</span>
        </p>
        <blockquote className="rs-q is-big">“{status.request}”</blockquote>
        <p className="rs-foot">
          <span>{madeLabel(draft, status)}</span>
        </p>
      </div>
    );
  }
  if (item.kind === "plan") return <PlanCard status={status} j={j} />;
  if (item.kind === "hand") {
    const who = item.who === "Writer" ? "A writer" : item.who;
    return (
      <div className="rs-cb is-hand">
        <p className="rs-ctx">
          <span>
            {who} handed in {item.n}
          </span>
        </p>
        <Claim f={item.f} />
        <Quote f={item.f} status={status} pass still={still} />
        <p className="rs-foot is-pass">
          {FOUND}
          <span>{item.n > 1 ? `and ${item.n - 1} more` : ""}</span>
        </p>
      </div>
    );
  }
  if (item.kind === "land") {
    const secs = draft?.sections.filter((s) => item.sections.includes(s.number)) ?? [];
    const cites = secs.flatMap((s) => s.blocks).flatMap((b) => b.citations);
    const ok = cites.filter((c) => c.check === "verified").length;
    const f = landQuote(item, draft);
    return (
      <div className="rs-cb is-land">
        <p className="rs-ctx">
          <span>{sectionsWords(item.sections)} written, then checked</span>
        </p>
        {cites.length ? (
          <p className="rs-big">
            <b className="num">{ok}</b> of {cites.length} quotes found word for word
          </p>
        ) : (
          <p className="rs-big is-none">no quotes cited in them</p>
        )}
        {f && <Quote f={f} status={status} size="small" pass still={still} />}
        <p className="rs-foot is-pass">{ok > 0 ? FOUND : <span />}</p>
      </div>
    );
  }
  const c = cited(item.f);
  return (
    <div className="rs-cb is-reel">
      <p className="rs-ctx">
        <span>Found earlier</span>
        <span>{c ? `cited in section ${c.section}` : "not yet cited"}</span>
      </p>
      <Claim f={item.f} />
      <Quote f={item.f} status={status} pass={false} still={still} />
      <p className="rs-foot">{FOUND}</p>
    </div>
  );
}

function Claim({ f }: { f: Seen }) {
  const point = pointOf(f.a);
  if (!point) return null;
  return (
    <>
      <p className="rs-claim">{point}</p>
      <i className="rs-join" aria-hidden="true" />
    </>
  );
}

/** The plan: the lines of research, numbered; those code added itself are said so when the plan's own words show
 * which they are. */
function PlanCard({ status, j }: { status: RunStatus; j: Journal }) {
  const topics = [...new Set(status.researchers.map((r) => topicOf(r.angle)))];
  const detail = status.stages?.find((s) => s.name === "plan")?.detail ?? "";
  const planned = Number(detail.match(/^(\d+)/)?.[1] ?? NaN);
  const added = Number.isFinite(planned) ? topics.length - planned : NaN;
  const said = [...j.events].reverse().find((e) => e.a.kind === "plan" && e.a.who === "Lead")?.a.text ?? "";
  const missing = topics.filter((t) => !said.includes(t));
  const byCode = added > 0 && missing.length === added ? new Set(missing) : new Set<string>();
  return (
    <div className="rs-cb is-plan">
      <p className="rs-ctx">
        <span>Plan</span>
        <span>{Number.isFinite(planned) ? `${planned} lines planned${added > 0 ? `, ${added} added by code` : ""}` : `${topics.length} lines`}</span>
      </p>
      <ol className="rs-plan">
        {topics.map((name, i) => (
          <li key={name}>
            <span>{i + 1}</span>
            <b>{name}</b>
            {byCode.has(name) && <em>by code</em>}
          </li>
        ))}
      </ol>
    </div>
  );
}

function ReadyCard({ status, draft, t, live, onOpenReport }: { status: RunStatus; draft: Draft | null; t: Tallies; live: boolean; onOpenReport: () => void }) {
  const button = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (live) button.current?.focus({ preventScroll: true });
  }, [live]);
  const bad = t.checked - t.citations;
  const items = draft ? draft.flags.filter((f) => !f.resolved).length : null;
  const end = endOf(status);
  const cost = costShort(status.usage?.cost_usd ?? null);
  return (
    <div className="rs-cb is-ready">
      <h2 className="rs-done">
        Ready
        <span className="num">{end !== null ? mmss(end) : ""}</span>
      </h2>
      <ul className="rs-facts">
        <li>
          <span className="rs-mark">
            {TICK}
            {t.citations} of {t.checked}
          </span>
          quotes found word for word
        </li>
        {bad > 0 && (
          <li className="is-bad">
            {TRI}
            {bad} marked for staff
          </li>
        )}
        {items !== null && (
          <li>
            <i className="rs-box" aria-hidden="true" />
            {items} {items === 1 ? "item" : "items"} for staff to decide
          </li>
        )}
      </ul>
      <p className="rs-btns">
        <button ref={button} type="button" className="btn btn-primary btn-big" onClick={onOpenReport} disabled={!draft}>
          Open the report
        </button>
        {cost && <small className="num">{cost}</small>}
      </p>
    </div>
  );
}

function StoppedCard({ status, sections, onRead }: { status: RunStatus; sections: SectionView[]; onRead?: () => void }) {
  const client = useClient();
  const choice = useOutside().allowed;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const written = sections.filter((s) => s.state === "ready").length;
  const end = endOf(status);
  async function again() {
    setBusy(true);
    try {
      const input = againInput(status);
      const { run_id } = await client.startRun(input);
      afterStart(client, startedRow(run_id, input));
      navigate({ page: "run", runId: run_id });
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }
  return (
    <div className="rs-cb is-stopped" role="alert">
      <h2 className="rs-done">
        <span>
          <i className="rs-sq is-big" aria-hidden="true" />
          Stopped
        </span>
        <span className="num">{end !== null ? mmss(end) : ""}</span>
      </h2>
      <p className="rs-reason">{friendlyDates(status.error?.message ?? "")}</p>
      <ul className="rs-facts">
        {status.error?.saved && <li>{status.error.saved}</li>}
        <li>
          <small>{written} of 12 sections written</small>
          {onRead && (
            <button type="button" className="link-btn rs-read" onClick={onRead}>
              Open what was written
            </button>
          )}
        </li>
      </ul>
      {error && <p className="field-error">{error}</p>}
      <p className="rs-btns">
        <button type="button" className="btn btn-primary btn-big" onClick={again} aria-busy={busy || undefined}>
          {busy ? "Starting…" : "Try again"}
        </button>
        {choice && (
          <a className="rs-link" href={href({ page: "settings" })}>
            Settings
          </a>
        )}
      </p>
    </div>
  );
}

// ---------------------------------------------------------------- the right: the draft's 12 sections

const LINE = 19;
const ROW_BASE = 6;
/** A section's count beside its marks: 52 px, and 72 when it gives quotes found and quotes marked for staff both, so
 * the marks never run under it. */
const countWidth = (s: SectionView) => (s.state === "ready" && s.n !== 12 && s.bad > 0 && s.cites - s.bad > 0 ? 72 : 52);

function DraftPage({ phase, draft, sections, ring, onOpenReport }: { phase: Phase; draft: Draft | null; sections: SectionView[]; ring: Cited | null; onOpenReport?: () => void }) {
  const body = useRef<HTMLDivElement>(null);
  const size = useSize(body);
  const lines = allot(Math.floor((size.height - 12 * ROW_BASE) / LINE));
  const titled = sections[0]?.state === "ready" && draft?.title;
  return (
    <>
      <h2 className="rs-hd" id="rs-draft-h">
        <b>Draft</b>
        <span>{draftLine(phase, sections)}</span>
      </h2>
      <div className={`rs-page rs-in${onOpenReport ? " is-open" : ""}`} data-pin="page" onClick={onOpenReport}>
        <p className={`rs-ptitle${titled ? "" : " is-none"}`}>{titled ? draft!.title : "Audit procedure, 12-section template"}</p>
        <div className="rs-secs" ref={body}>
          {sections.map((s) => (
            <SectionRow key={s.n} s={s} lines={lines[s.n - 1]} width={Math.max(60, size.width - 18 - 164 - countWidth(s))} ring={ring && ring.section === s.n ? ring : null} />
          ))}
        </div>
      </div>
    </>
  );
}

function SectionRow({ s, lines, width, ring }: { s: SectionView; lines: number; width: number; ring: Cited | null }) {
  let bd: ReactNode = null;
  let ch: ReactNode = null;
  if (s.state === "ready" && s.n === 12) {
    const n = s.items ?? 0;
    const fit = Math.max(1, Math.floor(width / 11));
    bd = (
      <span className="rs-items" aria-hidden="true">
        {Array.from({ length: Math.min(n, fit) }, (_, i) => (
          <i key={i} className="rs-box" style={{ ["--i" as string]: i }} />
        ))}
      </span>
    );
    ch = `${n} ${n === 1 ? "item" : "items"}`;
  } else if (s.state === "ready") {
    const packed = pack(s.blocks, width, lines);
    bd = (
      <span className={`rs-marks is-${packed.size}`} aria-hidden="true">
        {packed.lines.map((line, i) => (
          <span key={i} className="rs-ml">
            {line.map((p, k) => (
              <span key={k} className="rs-b">
                {p.dash && <i className="rs-dash" />}
                {p.marks.map((m) => (
                  <i key={m.index} className={`rs-m${m.mark === "bad" ? " is-bad" : ""}${ring && ring.blockId === p.id && ring.index === m.index ? " is-ring" : ""}`} />
                ))}
              </span>
            ))}
            {i === packed.lines.length - 1 && packed.hidden > 0 && <span className="rs-mmore">+{packed.hidden}</span>}
          </span>
        ))}
      </span>
    );
    ch = s.cites ? (
      <>
        {s.cites - s.bad > 0 && (
          <span className="rs-fk">
            {TICK}
            {s.cites - s.bad}
          </span>
        )}
        {s.bad > 0 && (
          <span className="rs-rk">
            {TRI}
            {s.bad}
          </span>
        )}
      </>
    ) : (
      "no source"
    );
  } else if (s.state === "writing") {
    bd = <i className="rs-pen" aria-hidden="true" />;
  } else if (s.state === "back") {
    bd = (
      <span>
        <b>sent back by code</b>, fixing
      </span>
    );
  } else if (s.state === "checking") {
    bd = "code is checking";
  } else if (s.state === "last3") {
    bd = "built by code from the others, last";
  } else if (s.state === "last12") {
    bd = "comes last, with every writer’s items";
  } else if (s.state === "unwritten") {
    bd = "not written";
  }
  if ((s.state === "writing" || s.state === "back" || s.state === "checking") && s.since !== null) ch = <span className="num">{mmss(s.since)}</span>;
  return (
    <div className={`rs-sec is-${s.state}`} style={{ height: ROW_BASE + lines * LINE }} data-sec={s.n} data-pin={`sec-${s.n}`}>
      <span className="rs-no">{s.n}</span>
      <span className="rs-ti">{s.title}</span>
      <span className="rs-bd">{bd}</span>
      <span className="rs-ch" style={{ flexBasis: countWidth(s) }}>
        {ch}
      </span>
    </div>
  );
}

// ---------------------------------------------------------------- the bottom: the clock, the line about now, the strip

function TimeStrip({ status, phase, T, t }: { status: RunStatus | null; phase: Phase; T: number; t: Tallies | null }) {
  const track = useRef<HTMLDivElement>(null);
  const { width } = useSize(track);
  const st = status ? strip(status, phase, T) : null;
  const cap = status && t ? caption(phase, status, t) : { a: "", b: "" };
  const shown = st ? st.end : 0;
  return (
    <footer className="rs-time" data-pin="time">
      <div className="rs-clock">
        <p className="rs-clock-t num" aria-label={phase === "ready" || phase === "stopped" ? `Took ${mmss(shown)}` : `${mmss(shown)} so far`}>
          {mmss(shown)}
        </p>
        <p className="rs-usual">{status?.typical_seconds ? `usually about ${mmss(status.typical_seconds)}` : ""}</p>
      </div>
      <div className="rs-cap">
        <b>{cap.a}</b>
        <span>{cap.b}</span>
      </div>
      <div className="rs-track" ref={track} aria-hidden="true">
        {st && width > 0 && <Track st={st} width={width} />}
      </div>
    </footer>
  );
}

function Track({ st, width }: { st: Strip; width: number }) {
  const x = (s: number) => Math.round((Math.max(0, s) / st.domain) * width * 10) / 10;
  let labelX = 0;
  const first = st.stages[0]?.a ?? st.end;
  return (
    <svg width={width} height={84} viewBox={`0 0 ${width} 84`}>
      <line x1={0} x2={width} y1={33} y2={33} className="rs-tr-rule" />
      {st.end > 0 && <rect x={0} y={30} width={x(Math.min(st.end, first))} height={6} className="rs-tr-wait" />}
      {st.stages.map((g, i) => {
        const x0 = x(g.a) + (i ? 1.5 : 0);
        const x1 = Math.max(x0 + 1, x(g.b));
        const lx = Math.max(x0, labelX);
        labelX = lx + g.label.length * 6.1 + 12;
        return (
          <g key={g.name}>
            <rect x={x0} y={30} width={x1 - x0} height={6} className="rs-tr-stage" />
            <text x={lx} y={20} className={g.on ? "is-on" : "is-past"}>
              {g.label}
            </text>
            {lx > x0 + 2 && <path d={`M${x0 + 0.5} 28V24H${lx - 3}`} className="rs-tr-lead" />}
          </g>
        );
      })}
      {st.researchers.map(([a, b], i) => (
        <line key={`r${i}`} x1={x(a)} x2={x(b)} y1={42.5 + (i % 8) * 3} y2={42.5 + (i % 8) * 3} className="rs-tr-hair" />
      ))}
      {st.writers.map(([a, b], i) => (
        <line key={`w${i}`} x1={x(a)} x2={x(b)} y1={42.5 + i * 3} y2={42.5 + i * 3} className="rs-tr-hair" />
      ))}
      {st.usual !== null && (
        <>
          <line x1={x(st.usual)} x2={x(st.usual)} y1={26} y2={66} className="rs-tr-usual" />
          <text x={x(st.usual) + 5} y={76}>
            usual {mmss(st.usual)}
          </text>
        </>
      )}
      {st.finish?.kind === "ready" && (
        <>
          <circle cx={x(st.finish.at)} cy={33} r={5.5} className="rs-tr-end" />
          <text x={x(st.finish.at) - 4} y={52} textAnchor="end" className="is-on">
            ready at {mmss(st.finish.at)}
          </text>
        </>
      )}
      {st.finish?.kind === "stopped" && (
        <>
          <rect x={x(st.finish.at) - 1} y={26} width={7} height={14} className="rs-tr-stop" />
          {/* after the mark, or before it when the mark is near the end of the strip */}
          <text x={x(st.finish.at) > width - 110 ? x(st.finish.at) - 4 : x(st.finish.at) + 10} y={52} textAnchor={x(st.finish.at) > width - 110 ? "end" : undefined} className="is-on">
            stopped at {mmss(st.finish.at)}
          </text>
        </>
      )}
    </svg>
  );
}

// ---------------------------------------------------------------- the line: the source's section, the quote, the draft

function Traces({ item, cited, status }: { item: CardItem | null; cited: (f: Seen) => Cited | null; status: RunStatus | null }) {
  const svg = useRef<SVGSVGElement>(null);
  const [paths, setPaths] = useState<{ d: string; dots: [number, number][] }[]>([]);
  const f = item && (item.kind === "hand" || item.kind === "reel") ? item.f : null;
  const c = item && item.kind !== "hand" && f ? cited(f) : item && item.kind === "land" ? { section: item.sections[0], blockId: "", index: -1 } : null;
  const key = `${item?.id ?? ""}|${c?.section ?? ""}|${(status?.sections_ready ?? []).length}`;
  useLayoutEffect(() => {
    const root = svg.current?.parentElement;
    if (!root) return;
    const measure = () => {
      const o = root.getBoundingClientRect();
      const box = (el: Element | null) => {
        if (!el) return null;
        const r = el.getBoundingClientRect();
        return r.width || r.height ? { x: r.left - o.left, y: r.top - o.top, w: r.width, h: r.height } : null;
      };
      const card = box(root.querySelector(".rs-card"));
      const cite = box(root.querySelector(".rs-card [data-cite]"));
      const out: { d: string; dots: [number, number][] }[] = [];
      if (!card) return setPaths(out);
      const cy = cite ? cite.y + cite.h / 2 : card.y + 40;
      if (f && f.a.section_ref) {
        const tile = Array.from(root.querySelectorAll<HTMLElement>("[data-tile]")).find((el) => el.dataset.tile?.endsWith(`|${f.a.section_ref}`) && el.classList.contains("is-ring"));
        const tb = box(tile ?? null);
        const rb = box(tile?.closest(".rs-row") ?? null);
        if (tb && rb && cite) {
          const x0 = tb.x + tb.w / 2;
          const y0 = tb.y + tb.h + 3;
          const y1 = rb.y + rb.h - 0.5;
          const x1 = rb.x + rb.w;
          out.push({ d: `M${x0} ${y0}V${y1}H${x1}C${x1 + 22} ${y1} ${card.x - 22} ${cy} ${card.x} ${cy}`, dots: [[x0, y0], [card.x, cy]] });
        }
      }
      if (c && cite) {
        const sec = box(root.querySelector(`[data-sec="${c.section}"]`));
        if (sec) {
          const x0 = card.x + card.w;
          const x1 = sec.x - 16;
          const y1 = sec.y + 13;
          out.push({ d: `M${x0} ${cy}C${x0 + 22} ${cy} ${x1 - 22} ${y1} ${x1} ${y1}H${sec.x - 6}`, dots: [[x0, cy], [sec.x - 6, y1]] });
        }
      }
      setPaths(out);
    };
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(measure);
    ro.observe(root);
    return () => ro.disconnect();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return (
    <svg ref={svg} className="rs-traces" aria-hidden="true" key={key}>
      {paths.map((p, i) => (
        <g key={i}>
          <path d={p.d} pathLength={1} />
          {p.dots.map(([x, y], k) => (
            <circle key={k} cx={x} cy={y} r={k ? 2.5 : 2} />
          ))}
        </g>
      ))}
    </svg>
  );
}
