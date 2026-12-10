// The library block on a canvas: every section of the library a tick, laid out once. Read sections darken, those
// with a quote found are lit, the sections the first searches reached are ringed while the research is planned,
// and the section of the quote on the card is circled. Drawn again only when something it shows has changed, and
// frame by frame only while something moves (the searches' sweep, a section just lit, sections being read).
import { useEffect, useMemo, useRef } from "react";
import type { RunStatus } from "../../api/types";
import { layout, refPlaces, searchedRefs, tickAt, type LibraryRow } from "./library";
import type { Phase } from "./model";

interface Props {
  rows: LibraryRow[];
  status: RunStatus | null;
  phase: Phase;
  /** The run's time now, in seconds. */
  T: number;
  /** When the page saw the searches at work; null when it did not. */
  sweepFrom: number | null;
  /** The section on the card. */
  focus: string | null;
  /** Researchers reading with nothing handed in yet: their sections breathe. */
  reading: boolean;
  still: boolean;
  width: number;
  height: number;
}

function colours() {
  const css = getComputedStyle(document.documentElement);
  const v = (name: string, fallback: string) => css.getPropertyValue(name).trim() || fallback;
  return { ink: v("--ink", "#15213b"), ink3: v("--ink-3", "#586377"), ink4: v("--ink-4", "#8b94a3"), lamp: v("--found", "#f8d878") };
}

export function LibraryBlock({ rows, status, phase, T, sweepFrom, focus, reading, still, width, height }: Props) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const lit = useRef(new Map<number, number>());
  const box = useMemo(() => layout(rows, Math.max(40, width), Math.max(30, height)), [rows, width, height]);
  const scale = useMemo(() => Math.max(1, Math.round((typeof window !== "undefined" ? window.devicePixelRatio : 1) || 1)), []);
  // Drawn at the prototype's sizes for a 2 px pitch (a section a 1 by 4 tick in a 6 px row), a little larger when
  // a small library leaves room, never chunky.
  const k = Math.min(box.pitch / 2, 1.5);

  // The plain block, drawn once for its size.
  const base = useMemo(() => {
    if (typeof document === "undefined" || !rows.length) return null;
    const c = document.createElement("canvas");
    c.width = Math.round(box.width * scale);
    c.height = Math.round(box.height * scale);
    const g = c.getContext("2d");
    if (!g) return null;
    const { ink4 } = colours();
    g.setTransform(scale, 0, 0, scale, 0, 0);
    g.fillStyle = ink4;
    g.globalAlpha = 0.6;
    for (const r of rows) {
      const first = box.start.get(r.source_id)!;
      for (let p = 0; p < r.sections; p++) {
        const { x, y } = tickAt(box, first + p);
        g.fillRect(x, y + k, k, 4 * k);
      }
    }
    return c;
  }, [rows, box, scale, k]);

  const marks = useMemo(() => {
    const read: number[] = [];
    const found: number[] = [];
    for (const src of status?.sources ?? []) {
      const first = box.start.get(src.source_id);
      if (first === undefined) continue;
      for (const p of src.read) read.push(first + p);
      for (const p of src.found) found.push(first + p);
    }
    const places = refPlaces(status);
    const place = (ref: string | null) => {
      const at = ref ? places.get(ref) : undefined;
      const first = at ? box.start.get(at.source_id) : undefined;
      return at && first !== undefined ? first + at.position : null;
    };
    // The sections the searches reached: ringed where the run knows their place (the library does not list its
    // sections, so a section not yet read has none), and their sources marked.
    const refs = searchedRefs(status);
    const hits = refs.map(place).filter((h): h is number => h !== null);
    const shelves = [...new Set(refs.map((r) => r.split("#")[0]))]
      .map((id) => rows.find((r) => r.source_id === id))
      .filter((r): r is LibraryRow => Boolean(r))
      .map((r) => ({ from: box.start.get(r.source_id)!, count: r.sections }));
    return { read, found, hits, shelves, focus: place(focus) };
  }, [status, box, focus, rows]);

  // When each lit section was first seen lit, for the moment it lights; those lit before the page opened do not.
  const opened = useRef(false);
  for (const i of marks.found) if (!lit.current.has(i)) lit.current.set(i, opened.current ? T : -9);
  opened.current = opened.current || rows.length > 0;

  const sweeping = !still && sweepFrom !== null && T >= sweepFrom && T < sweepFrom + 1.1;
  const popping = !still && [...lit.current.values()].some((t) => T - t < 0.7);
  const breathing = !still && reading;
  const rings = phase === "search" || phase === "plan" || phase === "queued";

  useEffect(() => {
    const c = canvas.current;
    if (!c) return;
    const g = c.getContext("2d");
    if (!g) return;
    c.width = Math.round(box.width * scale);
    c.height = Math.round(box.height * scale);
    const { ink, ink3, lamp } = colours();
    const plain = (i: number) => {
      const p = tickAt(box, i);
      g.fillRect(p.x, p.y + k, k, 4 * k);
    };
    let frame = 0;
    const started = performance.now();
    const draw = () => {
      const now = T + (performance.now() - started) / 1000;
      g.setTransform(1, 0, 0, 1, 0, 0);
      g.clearRect(0, 0, c.width, c.height);
      if (base) g.drawImage(base, 0, 0);
      g.setTransform(scale, 0, 0, scale, 0, 0);
      if (sweeping && sweepFrom !== null) {
        // The searches pass over every shelf at once.
        const y = ((now - sweepFrom) / 1.1) * (box.height + 40) - 20;
        g.fillStyle = ink3;
        for (let i = 0; i < box.total; i++) if (Math.abs(tickAt(box, i).y - y) < 18) plain(i);
      }
      if (rings) {
        // The sources the searches reached, a shade darker, so the planning stretch shows where the run will read.
        g.fillStyle = ink3;
        g.globalAlpha = 0.7;
        for (const sh of marks.shelves) for (let n = 0; n < sh.count; n++) plain(sh.from + n);
        g.globalAlpha = 1;
        g.strokeStyle = ink3;
        g.lineWidth = 1;
        for (const i of marks.hits) {
          const p = tickAt(box, i);
          g.beginPath();
          g.arc(p.x + 0.5 * k, p.y + 3 * k, 3.5 * k, 0, 7);
          g.stroke();
        }
      }
      const litSet = new Set(marks.found);
      g.fillStyle = ink;
      for (const i of marks.read) {
        if (litSet.has(i)) continue;
        const p = tickAt(box, i);
        g.globalAlpha = breathing ? 0.55 + 0.45 * Math.cos(now * 2.6 + i) ** 2 : 1;
        g.fillRect(p.x - 0.5 * k, p.y, 2 * k, 6 * k);
      }
      g.globalAlpha = 1;
      // Found word for word: a soft lamp around the section, the section lit with its ink line, and an ink edge.
      g.fillStyle = lamp;
      for (const i of marks.found) {
        const p = tickAt(box, i);
        const age = now - (lit.current.get(i) ?? -9);
        const pop = still ? 0 : Math.max(0, Math.min(1, 1 - age / 0.7));
        g.globalAlpha = 0.3 + 0.25 * pop;
        g.beginPath();
        g.arc(p.x + 0.5 * k, p.y + 3 * k, 5.5 * k + 5 * pop, 0, 7);
        g.fill();
      }
      g.globalAlpha = 1;
      for (const i of marks.found) {
        const p = tickAt(box, i);
        g.fillStyle = lamp;
        g.fillRect(p.x - 1.5 * k, p.y - 0.5 * k, 4 * k, 7 * k);
        g.strokeStyle = ink;
        g.lineWidth = 0.75;
        g.strokeRect(p.x - 1.5 * k, p.y - 0.5 * k, 4 * k, 7 * k);
        g.fillStyle = ink;
        g.fillRect(p.x, p.y + k, k, 4 * k);
      }
      if (marks.focus !== null) {
        const p = tickAt(box, marks.focus);
        g.strokeStyle = ink;
        g.lineWidth = 1.25;
        g.beginPath();
        g.arc(p.x + 0.5 * k, p.y + 3 * k, 6.5 * k, 0, 7);
        g.stroke();
      }
      if (sweeping || popping || breathing) frame = requestAnimationFrame(draw);
    };
    draw();
    return () => cancelAnimationFrame(frame);
  }, [base, box, marks, scale, k, T, sweeping, sweepFrom, popping, breathing, rings, still]);

  return <canvas ref={canvas} className="rs-lib-canvas" style={{ width: box.width, height: box.height }} aria-hidden="true" />;
}
