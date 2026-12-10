// The run drawn large, left to right: search, plan, read, write, check, then the draft's 12 sections. The stage
// in progress is large and detailed; finished stages settle small and quiet; later stages wait as faint
// outlines. Marks and words are laid out by the page (so words never meet lines); traces are drawn over them in
// the gutters between columns, measured from the marks after each change.
import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";
import type { Draft, RunStatus } from "../../api/types";
import { TEMPLATE } from "../../lib/template";
import type { MarkState, RunModel } from "../light/mapModel";
import { latest, previews, sectionsWords, topicViews, type Column, type ColumnMode, type Focus, type Last } from "./stageModel";

interface Edge {
  key: string;
  from: string;
  to: string;
  /** Join through a point between two columns (the findings, shared by every writer). */
  via?: "merge";
}
interface Drawn {
  key: string;
  d: string;
}

const WRITER_WORDS: Record<MarkState, string> = { waiting: "Waiting", working: "Writing…", checking: "Being checked", done: "Done", failed: "Stopped" };

function Mark({ state, shape = "dot", size = "m", flash, anchor }: { state: MarkState; shape?: "dot" | "square"; size?: "s" | "m" | "l"; flash?: string | null; anchor?: string }) {
  return (
    <span className={`sm sm-${shape} sm-${size} is-${state}`} data-in={anchor} data-out={anchor}>
      {flash && <span key={flash} className="sm-flash" />}
    </span>
  );
}

/** A full-width row with a rule through its mark, so traces meet the column's edges and never its words. */
function Spine({ id, side = "both", children }: { id: string; side?: "both" | "out"; children: ReactNode }) {
  return (
    <span className={`spine is-${side}`} data-in={side === "both" ? id : undefined} data-out={id}>
      {children}
    </span>
  );
}

/** A column: its name and, beneath, what it did; in short when the column is narrow. */
function Col({ name, mode, label, detail, short, children, wide }: { name: Column; mode: ColumnMode; label: string; detail: string | null; short?: string | null; children: ReactNode; wide?: boolean }) {
  const said = mode === "focus" || short === undefined ? detail : short;
  return (
    <div className={`sc sc-${name} is-${mode}${wide ? " is-wide" : ""}`} style={{ viewTransitionName: `stage-${name}` } as CSSProperties}>
      <p className="sc-h">
        <b>{label}</b>
        <span>{said ?? " "}</span>
      </p>
      <div className="sc-body">{children}</div>
    </div>
  );
}

interface Props {
  model: RunModel;
  status: RunStatus;
  draft: Draft | null;
  focus: Focus;
  modes: Record<Column, ColumnMode>;
  /** The run is over and shown settled: the sections can morph into the report's outline. */
  settled: boolean;
  still?: boolean;
}

export function StageMap({ model, status, draft, focus, modes, settled, still = false }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const [drawn, setDrawn] = useState<Drawn[]>([]);
  const [sparks, setSparks] = useState<Drawn[]>([]);
  const [flashes, setFlashes] = useState<Record<string, string>>({});
  const seenReady = useRef<number[] | null>(null);
  const seenFindings = useRef<Record<string, string> | null>(null);
  const timers = useRef(new Set<ReturnType<typeof setTimeout>>());
  const topics = topicViews(model, status);
  const pre = previews(draft);
  const ready = new Set(model.ready);
  const started = (m: ColumnMode) => m !== "waiting";
  const researchers = topics.reduce((n, t) => n + t.parts.length, 0);
  // Each researcher on its own line while reading is in focus, when they all fit; by topic when they do not.
  const [room, setRoom] = useState(0);
  const rowH = Math.min(36, Math.max(28, (typeof window === "undefined" ? 800 : window.innerHeight) * 0.037)) + 3;
  // Before the sheet is measured (or where it cannot be), up to ten researchers are taken to fit.
  const roomy = room > 0 ? topics.length * 34 + researchers * rowH + (topics.length - 1) * 18 <= room : researchers <= 10;
  const oneByOne = modes.read === "focus" && roomy;
  // By topic, two lines each where they fit; one line each where they do not.
  const twoLines = room > 0 ? topics.length * 50 + (topics.length - 1) * 10 <= room : topics.length <= 8;

  // Which traces exist: only between stages the status says have started, and to researchers that have.
  const edges: Edge[] = [];
  if (model.searches > 0 && started(modes.plan)) edges.push({ key: "s-l", from: "search", to: "lead" });
  if (started(modes.read) && oneByOne)
    topics.forEach((t, i) => t.parts.forEach((p, j) => p.state !== "waiting" && edges.push({ key: `l-r${i}-${j}`, from: "lead", to: `r-${i}-${j}` })));
  else if (started(modes.read)) topics.forEach((t, i) => t.state !== "waiting" && edges.push({ key: `l-t${i}`, from: "lead", to: `topic-${i}` }));
  const writerIds = model.writers ? model.writers.map((_, i) => `writer-${i}`) : ["writer-0"];
  if (started(modes.write)) {
    topics.forEach((_, i) => edges.push({ key: `t${i}-m`, from: `topic-${i}`, to: "merge", via: "merge" }));
    writerIds.forEach((w) => edges.push({ key: `m-${w}`, from: "merge", to: w, via: "merge" }));
  }
  if (started(modes.check)) writerIds.forEach((w) => edges.push({ key: `${w}-c`, from: w, to: "check" }));
  for (const n of model.ready) edges.push({ key: `c-${n}`, from: "check", to: `cell-${n}` });
  const edgeKey = edges.map((e) => e.key).join("|");

  // Measure the marks and draw the traces between them. Runs after each change, never per frame.
  useLayoutEffect(() => {
    const root = box.current;
    if (!root) return;
    const measure = () => {
      const base = root.getBoundingClientRect();
      setRoom(Math.max(0, Math.floor(base.height) - 44));
      const at = (id: string, side: "in" | "out") => {
        const el = root.querySelector<HTMLElement>(`[data-${side}="${id}"]`);
        if (!el) return null;
        const r = el.getBoundingClientRect();
        return { x: (side === "in" ? r.left : r.right) - base.left, y: r.top + r.height / 2 - base.top };
      };
      const readCol = root.querySelector<HTMLElement>(".sc-read")?.getBoundingClientRect();
      const writeCol = root.querySelector<HTMLElement>(".sc-write")?.getBoundingClientRect();
      const merge = readCol && writeCol ? { x: (readCol.right + writeCol.left) / 2 - base.left, y: base.height / 2 + 14 } : null;
      const out: Drawn[] = [];
      for (const e of edges) {
        const a = e.from === "merge" ? merge : at(e.from, "out");
        const b = e.to === "merge" ? merge : at(e.to, "in");
        if (!a || !b) continue;
        out.push({ key: e.key, d: curve(a, b) });
      }
      setDrawn((before) => (JSON.stringify(before) === JSON.stringify(out) ? before : out));
    };
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => measure());
    ro.observe(root);
    return () => ro.disconnect();
    // The marks move only when the model or the layout changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [edgeKey, focus, JSON.stringify(modes), model.ready.length, topics.length, oneByOne]);

  // A group that passed its check sends a spark from its writer, through the check, to its sections.
  useEffect(() => {
    const before = seenReady.current;
    seenReady.current = model.ready;
    if (still || before === null || model.ready.length < before.length) return;
    const fresh = model.ready.filter((n) => !before.includes(n));
    if (!fresh.length || fresh.length > 4) return;
    const root = box.current;
    if (!root) return;
    requestAnimationFrame(() => {
      const base = root.getBoundingClientRect();
      const pt = (id: string, side: "in" | "out") => {
        const el = root.querySelector<HTMLElement>(`[data-${side}="${id}"]`);
        if (!el) return null;
        const r = el.getBoundingClientRect();
        return { x: (side === "in" ? r.left : r.right) - base.left, y: r.top + r.height / 2 - base.top };
      };
      const add: Drawn[] = [];
      for (const n of fresh) {
        const wi = model.writers ? model.writers.findIndex((w) => w.sections.includes(n)) : 0;
        const w = wi >= 0 ? pt(`writer-${wi}`, "out") : null;
        const cIn = pt("check", "in");
        const cOut = pt("check", "out");
        const cell = pt(`cell-${n}`, "in");
        if (!cOut || !cell) continue;
        const into = curve(cOut, cell);
        const d = w && cIn ? `${curve(w, cIn)} L${cOut.x.toFixed(1)},${cOut.y.toFixed(1)} ${into.replace(/^M[^C]*/, "")}` : into;
        add.push({ key: `${n}-${Date.now()}`, d });
      }
      if (add.length) setSparks((s) => [...s, ...add]);
    });
  }, [model.ready, model.writers, still]);

  // A quote found word for word: the researcher who found it flashes, once.
  useEffect(() => {
    const before = seenFindings.current;
    seenFindings.current = model.findings;
    if (still || before === null) return;
    const fresh = Object.entries(model.findings).filter(([angle, time]) => before[angle] !== time);
    if (!fresh.length || fresh.length > 6) return;
    const lit = Object.fromEntries(fresh.slice(-3));
    setFlashes((f) => ({ ...f, ...lit }));
    // Gone once it has played, so a mark drawn again (a column changing size) does not flash a second time.
    timers.current.add(setTimeout(() => setFlashes((f) => Object.fromEntries(Object.entries(f).filter(([angle, time]) => lit[angle] !== time))), 900));
  }, [model.findings, still]);
  useEffect(() => {
    const all = timers.current;
    return () => all.forEach(clearTimeout);
  }, []);

  const stage = model.stages;
  const searchAct = latest(status, "search", ["TraceBright"]);
  const planAct = latest(status, "plan", ["Lead"]);
  const flashOf = (angle: string) => flashes[angle] ?? null;

  return (
    <div className={`stage-map is-${focus}`} ref={box}>
      {/* Search */}
      <Col name="search" mode={modes.search} label="Search" detail={stage.search.detail ?? (modes.search === "waiting" ? null : "code")}>
        {modes.search === "waiting" ? (
          <span className="sc-ghost" />
        ) : (
          <>
            <Spine id="search" side="out">
              <span className="bars">
                {Array.from({ length: Math.min(model.searches, 16) }, (_, i) => (
                  <i key={i} className={stage.search.state === "done" ? "is-done" : ""} />
                ))}
              </span>
            </Spine>
            {modes.search === "focus" && searchAct && (
              <ol className="queries">
                {(status.activity ?? [])
                  .filter((a) => a.kind === "search" && a.who === "TraceBright")
                  .slice(-8)
                  .map((a) => {
                    const m = a.text.match(/^Searched the library for "(.+)": (\d+ sections? matched)$/);
                    return (
                      <li key={a.time + a.text}>
                        {m ? (
                          <>
                            <span className="q-text">“{m[1]}”</span>
                            <span className="q-n num">{m[2]}</span>
                          </>
                        ) : (
                          <span className="q-text">{a.text}</span>
                        )}
                      </li>
                    );
                  })}
              </ol>
            )}
          </>
        )}
      </Col>
      <span className="sg" />
      {/* Plan */}
      <Col name="plan" mode={modes.plan} label="Plan" detail={stage.plan.detail ?? (modes.plan === "waiting" ? null : "the lead")} short={planShort(stage.plan.detail, topics.length, modes.plan)}>
        {modes.plan === "waiting" ? (
          <span className="sc-ghost" />
        ) : (
          <>
            <Spine id="lead">
              <Mark state={model.lead} size={modes.plan === "focus" ? "l" : "m"} />
            </Spine>
            {modes.plan === "focus" && planAct && <p className="sc-say">{planAct.text}</p>}
          </>
        )}
      </Col>
      <span className="sg" />
      {/* Read */}
      <Col name="read" mode={modes.read} label="Read" detail={stage.read.detail} short={researchers ? `${researchers} ${researchers === 1 ? "researcher" : "researchers"}` : null} wide={modes.read === "focus"}>
        {modes.read === "waiting" || topics.length === 0 ? (
          <span className="sc-ghost is-tall" />
        ) : oneByOne ? (
          <ul className="groups">
            {topics.map((t, i) => (
              <li key={t.name} className={`group is-${t.state}`}>
                <p className="group-h">
                  <span className="group-name">{t.name}</span>
                  <span className="group-count num">
                    {t.parts.length > 1 ? `${t.parts.length} researchers, ` : ""}
                    {t.read} read, {t.found} {t.found === 1 ? "quote" : "quotes"}
                  </span>
                </p>
                <ul className="rs">
                  {t.rows.map(({ part, last }, j) => (
                    <li key={part.angle} className={`r is-${part.state}`}>
                      <span className="r-mark" data-in={`r-${i}-${j}`} title={part.angle}>
                        <Mark state={part.state} flash={flashOf(part.angle)} />
                      </span>
                      <Now state={part.state} last={last} />
                      <span className="r-count num" aria-hidden="true">
                        {part.state === "waiting" ? "" : `${part.read} read${part.found ? `, ${part.found} found` : ""}`}
                      </span>
                    </li>
                  ))}
                </ul>
              </li>
            ))}
          </ul>
        ) : modes.read === "focus" ? (
          <ul className={`topics${twoLines ? "" : " is-lines"}`} style={{ "--most": Math.max(1, ...topics.map((t) => t.parts.length)) } as CSSProperties}>
            {topics.map((t, i) => (
              <li key={t.name} className={`topic is-${t.state}`} title={`${t.name}: ${t.read} read, ${t.found} found`}>
                <span className="topic-marks" data-in={`topic-${i}`}>
                  {t.parts.map((p) => (
                    <Mark key={p.angle} state={p.state} flash={flashOf(p.angle)} />
                  ))}
                </span>
                <span className="topic-text" data-out={`topic-${i}`}>
                  <span className="topic-name">
                    {t.name}
                    <span className="topic-count num">
                      {t.parts.length > 1 ? `${t.parts.length} researchers, ` : ""}
                      {t.read} read, {t.found} {t.found === 1 ? "quote" : "quotes"}
                    </span>
                  </span>
                  <Now state={t.state} last={t.last} />
                </span>
              </li>
            ))}
          </ul>
        ) : (
          <ul className="topics-small">
            {topics.map((t, i) => (
              <li key={t.name} data-in={`topic-${i}`} data-out={`topic-${i}`} title={t.name}>
                {t.parts.map((p) => (
                  <Mark key={p.angle} state={p.state} size="s" flash={flashOf(p.angle)} />
                ))}
              </li>
            ))}
          </ul>
        )}
      </Col>
      <span className="sg" />
      {/* Write */}
      <Col name="write" mode={modes.write} label="Write" detail={stage.write.detail}>
        {modes.write === "waiting" ? (
          <span className="sc-ghost is-tall" />
        ) : modes.write === "focus" && model.writers ? (
          <ul className="writers">
            {model.writers.map((w, i) => (
              <li key={w.name} className={`writer is-${w.state}`} data-out={`writer-${i}`}>
                <span data-in={`writer-${i}`}>
                  <Mark state={w.state} shape="square" />
                </span>
                <span className="writer-text">
                  <span className="writer-name">{sectionsWords(w.sections)}</span>
                  <span className="writer-titles">{w.sections.map((n) => TEMPLATE[n - 1]).join(", ")}</span>
                </span>
                <span className="writer-state num">
                  {WRITER_WORDS[w.state]}
                  {w.state === "done" && w.citations ? `, ${w.citations} ${w.citations === 1 ? "quote" : "quotes"}` : ""}
                </span>
              </li>
            ))}
          </ul>
        ) : model.writers ? (
          <ul className="writers-small">
            {model.writers.map((w, i) => (
              <li key={w.name} title={`${sectionsWords(w.sections)}: ${WRITER_WORDS[w.state]}`}>
                <Mark state={w.state} shape="square" size="s" anchor={`writer-${i}`} />
              </li>
            ))}
          </ul>
        ) : (
          <Spine id="writer-0">
            <Mark state={model.writeState} shape="square" size={modes.write === "focus" ? "l" : "m"} />
          </Spine>
        )}
      </Col>
      <span className="sg" />
      {/* Check */}
      <Col name="check" mode={modes.check} label="Check" detail={stage.check.detail ?? (modes.check === "waiting" ? null : "code")} short={model.checked ? `${model.checked} checked` : modes.check === "waiting" ? null : "code"}>
        {modes.check === "waiting" ? (
          <span className="sc-ghost" />
        ) : (
          <>
            <Spine id="check">
              <Mark state={model.check} size={modes.check === "focus" ? "l" : "m"} />
            </Spine>
            {modes.check === "focus" && <p className="sc-say">Every quote is looked for, word for word, in its stored section.</p>}
          </>
        )}
      </Col>
      <span className="sg" />
      {/* Draft */}
      <Col name="draft" mode={modes.draft} label="Draft" detail={model.ready.length ? `${model.ready.length} of 12` : "12 sections"} wide={modes.draft === "focus"}>
        <ol className={`dcells${modes.draft === "focus" ? " is-rows" : ""}`}>
          {TEMPLATE.map((title, i) => {
            const n = i + 1;
            const p = pre.get(n);
            const isReady = ready.has(n);
            return (
              <li key={n} className={`dcrow${isReady ? " is-ready" : ""}`} style={settled ? ({ viewTransitionName: `sec-${n}` } as CSSProperties) : undefined}>
                <span className="dcell" data-in={`cell-${n}`}>
                  {n}
                </span>
                {modes.draft === "focus" && (
                  <span className="dc-text">
                    <span className="dc-title">{p?.title ?? title}</span>
                    {isReady && p?.first && <span className="dc-first">{p.first}</span>}
                  </span>
                )}
              </li>
            );
          })}
        </ol>
      </Col>
      <svg className="stage-traces" aria-hidden="true" focusable="false">
        {drawn.map((t) => (
          <path key={t.key} className="st-trace" pathLength={1} d={t.d} />
        ))}
        {sparks.map((s) => (
          <path key={s.key} className="st-spark" pathLength={100} d={s.d} onAnimationEnd={() => setSparks((all) => all.filter((x) => x.key !== s.key))} />
        ))}
      </svg>
    </div>
  );
}

/** The plan in short, under a narrow column: the lines of research the lead planned, as the run says ("6
 * lines of research" is "6 lines"; a follow-up researcher is not one of them); else the topics drawn. */
function planShort(detail: string | null, topics: number, mode: ColumnMode): string | null {
  const lines = detail?.match(/^(\d+) lines? of research/);
  if (lines) return `${lines[1]} ${lines[1] === "1" ? "line" : "lines"}`;
  if (topics) return `${topics} ${topics === 1 ? "topic" : "topics"}`;
  return mode === "waiting" ? null : "the lead";
}

/** What a researcher (or a topic) is doing: a quote it found, lit, with its citation; or what it reads. */
function Now({ state, last }: { state: MarkState; last: Last }) {
  if (state === "waiting") return <span className="now is-waiting">Waiting to start</span>;
  if (!last || state === "done" || state === "failed") return <span className="now">{state === "done" ? "Finished" : state === "failed" ? "Stopped" : "Starting"}</span>;
  if (last.kind === "finding")
    return (
      <span className="now is-found" key={last.time}>
        <mark className="lit">“{last.quote}”</mark>
        <span className="now-cite">{last.citation}</span>
      </span>
    );
  return (
    <span className="now" key={last.time}>
      {last.text}
    </span>
  );
}

function curve(a: { x: number; y: number }, b: { x: number; y: number }): string {
  const m = (a.x + b.x) / 2;
  return `M${a.x.toFixed(1)},${a.y.toFixed(1)} C${m.toFixed(1)},${a.y.toFixed(1)} ${m.toFixed(1)},${b.y.toFixed(1)} ${b.x.toFixed(1)},${b.y.toFixed(1)}`;
}
