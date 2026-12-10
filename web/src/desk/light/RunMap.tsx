// The run, drawn: the five stages flowing into the draft's 12 sections. Each agent is one mark that appears
// when the status says it started, breathes while it works and settles to ink when done. A researcher flashes
// yellow when code finds its quote word for word; a section's check sends a spark through to its cell,
// which locks as the section lands in the document. Everything here comes from the status.
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { LiveRun } from "../../hooks/useLiveRun";
import { useStore, type Store } from "../../lib/store";
import { TEMPLATE } from "../../lib/template";
import { curve, deriveModel, layout, nudge, STAGE_WORDS, STAGES, type MarkState, type Orientation, type RunModel } from "./mapModel";

const sameModel = (a: RunModel | null, b: RunModel | null) => JSON.stringify(a) === JSON.stringify(b);
const series = (ns: number[]) => (ns.length === 1 ? `${ns[0]}` : `${ns.slice(0, -1).join(", ")} and ${ns[ns.length - 1]}`);

function useWidth(fallback: number) {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(fallback);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (el.clientWidth) setWidth(el.clientWidth);
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([e]) => setWidth(Math.round(e.contentRect.width)));
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  return [ref, width] as const;
}

const WRITER_WORDS: Record<MarkState, string> = { waiting: "Waiting", working: "Writing", checking: "Being checked", done: "Done", failed: "Stopped" };

interface Spark {
  id: string;
  d: string;
}
interface Flash {
  id: string;
  x: number;
  y: number;
}

/** One agent's mark. */
function Agent({ x, y, r, state, shape = "circle", title }: { x: number; y: number; r: number; state: MarkState; shape?: "circle" | "square"; title?: string }) {
  const body =
    shape === "circle" ? <circle cx={x} cy={y} r={r} /> : <rect x={x - r} y={y - r} width={2 * r} height={2 * r} rx={2.5} />;
  return (
    <g className={`rm-agent is-${state}`} data-title={title}>
      {(state === "working" || state === "checking") && (
        <g className="rm-ring">{shape === "circle" ? <circle cx={x} cy={y} r={r + 2.5} /> : <rect x={x - r - 2.5} y={y - r - 2.5} width={2 * r + 5} height={2 * r + 5} rx={4} />}</g>
      )}
      <g className="rm-body">{body}</g>
    </g>
  );
}

interface Props {
  store: Store<LiveRun>;
  orientation?: Orientation;
  /** A finished run, drawn still: no sparks or flashes. */
  still?: boolean;
}

export function RunMap({ store, orientation = "down", still = false }: Props) {
  const model = useStore(store, (s) => (s.view ? deriveModel(s.view.status, s.view.draft) : null), sameModel);
  const [box, width] = useWidth(380);
  const lay = useMemo(() => (model ? layout(model, width, orientation) : null), [model, width, orientation]);
  const [sparks, setSparks] = useState<Spark[]>([]);
  const [flashes, setFlashes] = useState<Flash[]>([]);
  const [hover, setHover] = useState<{ text: string; x: number; y: number } | null>(null);
  const seenReady = useRef<number[] | null>(null);
  const seenFindings = useRef<Record<string, string> | null>(null);

  // A section that passed its check: a spark from its writer, through the check, to its cell.
  useEffect(() => {
    if (!model || !lay) return;
    const before = seenReady.current;
    seenReady.current = model.ready;
    if (still || before === null) return;
    if (model.ready.length < before.length) return;
    const fresh = model.ready.filter((n) => !before.includes(n));
    if (fresh.length === 0 || fresh.length > 4) return;
    const o = lay.orientation;
    const add: Spark[] = fresh.map((n) => {
      const cell = lay.cells[n - 1];
      const wi = model.writers?.findIndex((w) => w.sections.includes(n)) ?? 0;
      const from = model.writers ? (wi >= 0 ? lay.writers[wi] : null) : lay.writers[0];
      const into = curve(nudge(lay.check, 8, o), nudge(cell, -lay.cellH / 2 - 1, o), o);
      const d = from ? `${curve(nudge(from, 8, o), nudge(lay.check, -8, o), o)} ${into.replace(/^M/, "L")}` : into;
      return { id: `${n}-${Date.now()}`, d };
    });
    setSparks((s) => [...s, ...add]);
  }, [model, lay, still]);

  // A quote found word for word: the researcher who found it flashes.
  useEffect(() => {
    if (!model || !lay) return;
    const before = seenFindings.current;
    seenFindings.current = model.findings;
    if (still || before === null) return;
    const add: Flash[] = [];
    let index = 0;
    model.topics.forEach((t) =>
      t.parts.forEach((p) => {
        const at = lay.parts[index++];
        const time = model.findings[p.angle];
        if (at && time && time !== before[p.angle]) add.push({ id: `${p.angle}-${time}`, x: at.x, y: at.y });
      }),
    );
    // A jump (a replay scrubbed, a page opened late) lights nothing; a normal second lights a few at most.
    if (add.length && add.length <= 6) setFlashes((f) => [...f, ...add.slice(-3)]);
  }, [model, lay, still]);

  if (!model || !lay) return <div className="run-map" ref={box} />;
  const o = lay.orientation;
  const r = lay.r;
  const live = (s: MarkState | "working" | "done" | "waiting") => s !== "waiting";
  const readyCells = new Set(model.ready);

  // Words for each part of the picture, shown on hover or focus and read by screen readers.
  let index = 0;
  const topicWords = model.topics.map((t) => {
    const read = t.parts.reduce((n, p) => n + p.read, 0);
    const found = t.parts.reduce((n, p) => n + p.found, 0);
    const working = t.parts.filter((p) => p.state === "working");
    const now = working.find((p) => p.now)?.now;
    const state = working.length ? `${working.length === t.parts.length ? "Reading" : `${working.length} of ${t.parts.length} reading`}` : t.parts.every((p) => p.state === "waiting") ? "Waiting" : "Finished";
    return `${t.name}${t.parts.length > 1 ? `, in ${t.parts.length} parts` : ""}. ${state}: ${read} ${read === 1 ? "section" : "sections"} read, ${found} ${found === 1 ? "quote" : "quotes"} found${now ? `. Last: ${now}` : ""}.`;
  });
  const writerWords = (model.writers ?? []).map((w) => {
    const titles = w.sections.map((n) => TEMPLATE[n - 1]).join(", ");
    return `Writer of section${w.sections.length > 1 ? "s" : ""} ${series(w.sections)} (${titles}). ${WRITER_WORDS[w.state]}${w.state === "done" ? `, ${w.citations} ${w.citations === 1 ? "quote" : "quotes"} checked` : ""}.`;
  });

  return (
    <div className={`run-map is-${o}`} ref={box} style={{ height: lay.height }} onMouseLeave={() => setHover(null)}>
      <svg width={lay.width} height={lay.height} aria-hidden="true" focusable="false">
        {/* stage names, and what each has done */}
        {lay.labels.map((l) => {
          const state = l.stage === "draft" ? (model.ready.length === 12 ? "done" : model.ready.length ? "working" : "waiting") : model.stages[l.stage].state;
          const detail = l.stage === "draft" ? (model.ready.length ? `${model.ready.length} of 12` : "12 sections") : model.stages[l.stage].detail ?? (l.stage === "plan" ? "the lead" : l.stage === "check" ? "code" : "");
          const anchor = o === "down" ? "start" : "middle";
          return (
            <g key={l.stage} className={`rm-label is-${state}`}>
              <text x={l.x} y={l.y - (o === "down" ? 2 : 0)} textAnchor={anchor}>
                {STAGE_WORDS[l.stage]}
              </text>
              <text x={l.x} y={l.y + (o === "down" ? 12 : 13)} textAnchor={anchor} className="rm-detail">
                {detail}
              </text>
            </g>
          );
        })}
        {/* traces */}
        <g className="rm-traces">
          {lay.searches.map((p, i) => (
            <path key={`s${i}`} className={`rm-trace${live(model.lead) ? " is-live" : ""}`} pathLength={1} d={curve(nudge(p, 6, o), nudge(lay.lead, -7, o), o)} />
          ))}
          {lay.parts.map((p, i) => (
            <path key={`r${i}`} className="rm-trace is-live" pathLength={1} d={curve(nudge(lay.lead, 7, o), nudge(p, -r - 1, o), o)} />
          ))}
          {live(model.writeState) &&
            lay.parts.map((p, i) => <path key={`m${i}`} className="rm-trace is-live" pathLength={1} d={curve(nudge(p, r + 1, o), lay.merge, o)} />)}
          {live(model.writeState) &&
            lay.writers.map((w, i) => <path key={`w${i}`} className="rm-trace is-live" pathLength={1} d={curve(lay.merge, nudge(w, -8, o), o)} />)}
          {live(model.check) &&
            lay.writers.map((w, i) => <path key={`c${i}`} className="rm-trace is-live" pathLength={1} d={curve(nudge(w, 8, o), nudge(lay.check, -8, o), o)} />)}
          {lay.cells
            .filter((c) => readyCells.has(c.n))
            .map((c) => (
              <path key={`d${c.n}`} className="rm-trace is-live" pathLength={1} d={curve(nudge(lay.check, 8, o), nudge(c, -lay.cellH / 2 - 1, o), o)} />
            ))}
        </g>
        {/* marks */}
        {lay.searches.map((p, i) => (
          <rect key={`sb${i}`} className={`rm-search is-${model.stages.search.state}`} x={p.x - 1} y={p.y - 6} width={2} height={12} rx={1} />
        ))}
        {model.lead !== "waiting" && <Agent x={lay.lead.x} y={lay.lead.y} r={6.5} state={model.lead} />}
        {model.topics.flatMap((t) =>
          t.parts.map((p) => {
            const at = lay.parts[index++];
            return p.state === "waiting" && model.stages.read.state === "waiting" ? null : <Agent key={p.angle} x={at.x} y={at.y} r={r} state={p.state} />;
          }),
        )}
        {live(model.writeState) &&
          (model.writers
            ? model.writers.map((w, i) => <Agent key={w.name} x={lay.writers[i].x} y={lay.writers[i].y} r={6} state={w.state} shape="square" />)
            : [<Agent key="write" x={lay.writers[0].x} y={lay.writers[0].y} r={6} state={model.writeState} shape="square" />])}
        {live(model.check) && <Agent x={lay.check.x} y={lay.check.y} r={6.5} state={model.check} />}
        {lay.cells.map((c) => {
          const ready = readyCells.has(c.n);
          return (
            <g key={c.n} className={`rm-cell${ready ? " is-ready" : ""}`}>
              <rect x={c.x - lay.cellW / 2} y={c.y - lay.cellH / 2} width={lay.cellW} height={lay.cellH} rx={3} />
              <text x={c.x} y={c.y + 3.6} textAnchor="middle">
                {c.n}
              </text>
            </g>
          );
        })}
        {flashes.map((f) => (
          <circle key={f.id} className="rm-flash" cx={f.x} cy={f.y} r={r + 1} onAnimationEnd={() => setFlashes((all) => all.filter((x) => x.id !== f.id))} />
        ))}
        {sparks.map((s) => (
          <path key={s.id} className="rm-spark" pathLength={100} d={s.d} onAnimationEnd={() => setSparks((all) => all.filter((x) => x.id !== s.id))} />
        ))}
      </svg>
      {/* each topic and writer named on hover or focus */}
      {lay.topicBoxes.map((b, i) => (
        <button
          key={`t${i}`}
          type="button"
          className="rm-hit"
          style={{ left: b.x, top: b.y, width: b.w, height: b.h }}
          aria-label={topicWords[i]}
          onMouseEnter={() => setHover({ text: topicWords[i], x: b.x + b.w / 2, y: b.y })}
          onFocus={() => setHover({ text: topicWords[i], x: b.x + b.w / 2, y: b.y })}
          onBlur={() => setHover(null)}
        />
      ))}
      {model.writers &&
        live(model.writeState) &&
        model.writers.map((_, i) => (
          <button
            key={`w${i}`}
            type="button"
            className="rm-hit"
            style={{ left: lay.writers[i].x - 10, top: lay.writers[i].y - 10, width: 20, height: 20 }}
            aria-label={writerWords[i]}
            onMouseEnter={() => setHover({ text: writerWords[i], x: lay.writers[i].x, y: lay.writers[i].y - 10 })}
            onFocus={() => setHover({ text: writerWords[i], x: lay.writers[i].x, y: lay.writers[i].y - 10 })}
            onBlur={() => setHover(null)}
          />
        ))}
      {hover && (
        <p className="rm-tip" style={{ left: Math.max(8, Math.min(hover.x - 130, lay.width - 268)), top: hover.y }} aria-hidden="true">
          {hover.text}
        </p>
      )}
    </div>
  );
}

/** The run in words, for screen readers and for anyone who would rather read it. */
export function runInWords(model: RunModel): string {
  const parts: string[] = [];
  for (const n of STAGES) {
    const s = model.stages[n];
    if (s.state === "waiting") continue;
    parts.push(`${STAGE_WORDS[n]}${s.state === "done" ? " done" : ", working"}${s.detail ? `: ${s.detail}` : ""}`);
  }
  parts.push(`${model.ready.length} of 12 sections written and checked`);
  return `${parts.join(". ")}.`;
}
