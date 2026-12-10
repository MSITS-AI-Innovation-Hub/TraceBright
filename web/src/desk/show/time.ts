// The run screen's clock and its sizes: the moment shown (live, or a replay's playhead), ticking only while the run
// works, and the size of the parts laid out by measure.
import { useEffect, useLayoutEffect, useRef, useState, type RefObject } from "react";

/** Ticks per second while a run works: enough for the card's moments and the timers. */
const HZ = 8;

/** The moment on the screen, in seconds from the start of the run. `now` gives it; it is asked again several times
 * a second while `running`. */
export function useMoment(now: () => number, running: boolean, still: boolean): number {
  const [T, setT] = useState(now);
  const ask = useRef(now);
  ask.current = now;
  useEffect(() => {
    setT(ask.current());
    if (!running) return;
    const id = setInterval(() => setT(ask.current()), 1000 / (still ? 2 : HZ));
    return () => clearInterval(id);
  }, [running, still]);
  return running ? T : now();
}

export interface Size {
  width: number;
  height: number;
}

/** The size of an element, followed as it changes. */
export function useSize(ref: RefObject<HTMLElement | null>): Size {
  const [size, setSize] = useState<Size>({ width: 0, height: 0 });
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const measure = () => {
      const r = el.getBoundingClientRect();
      setSize((s) => (Math.abs(s.width - r.width) < 0.5 && Math.abs(s.height - r.height) < 0.5 ? s : { width: r.width, height: r.height }));
    };
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, [ref]);
  return size;
}

export function prefersStill(): boolean {
  return typeof window !== "undefined" && typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}
