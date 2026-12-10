// The drawn trace from the selected citation to its lit words in the source (or from a step to the item
// being decided). It measures the page each frame something moves and writes the line straight into the
// SVG, so following a scroll never re-renders anything.
import { useEffect, useRef } from "react";

const clamp = (v: number, a: number, b: number) => Math.max(a, Math.min(b, v));

export function Trace() {
  const svg = useRef<SVGSVGElement>(null);
  const group = useRef<SVGGElement>(null);
  const glow = useRef<SVGPathElement>(null);
  const line = useRef<SVGPathElement>(null);
  const bar = useRef<SVGPathElement>(null);
  const dotA = useRef<SVGCircleElement>(null);
  const dotB = useRef<SVGCircleElement>(null);

  useEffect(() => {
    const frame = svg.current?.parentElement;
    if (!frame) return;
    let raf = 0;
    let lastFrom: Element | null = null;
    let lastTo: Element | null = null;
    const reduce = window.matchMedia?.("(prefers-reduced-motion: reduce)");

    const hide = () => {
      group.current?.setAttribute("visibility", "hidden");
      lastFrom = lastTo = null;
    };

    const draw = () => {
      raf = 0;
      const from = frame.querySelector<HTMLElement>("[data-trace-from]");
      const to = frame.querySelector<HTMLElement>("[data-trace-to]");
      if (!from || !to || !svg.current || getComputedStyle(svg.current).display === "none") return hide();
      const kind = from.dataset.traceFrom;
      const sheetBox = frame.querySelector<HTMLElement>("[data-trace-box='sheet']");
      const sheet = frame.querySelector<HTMLElement>(".sheet");
      const toBox = to.closest<HTMLElement>("[data-trace-box]") ?? frame.querySelector<HTMLElement>(".light");
      if (!sheetBox || !sheet || !toBox) return hide();
      const fr = frame.getBoundingClientRect();
      const wrap = sheetBox.getBoundingClientRect();
      const box = toBox.getBoundingClientRect();
      const sheetRight = sheet.getBoundingClientRect().right;
      const a = from.getBoundingClientRect();
      const rects = to.getClientRects();
      if (!rects.length || a.width === 0) return hide();
      const end = frame.querySelector<HTMLElement>("[data-trace-last]")?.getClientRects() ?? rects;
      const top = rects[0].top;
      const bottom = (end.length ? end : rects)[(end.length ? end : rects).length - 1].bottom;
      const lo = wrap.top + 6;
      const hi = wrap.bottom - 6;
      const lo2 = box.top + 6;
      const hi2 = box.bottom - 6;
      const item = kind === "item";
      let y1 = item ? a.top + Math.min(14, a.height / 2) : a.bottom + 3;
      const x0 = item ? sheetRight - 18 : a.left + 6;
      const xb = item ? to.getBoundingClientRect().left - 6 : box.left + 14;
      let y2 = item ? top + (bottom - top) / 2 : Math.max(top, lo2) + 9;
      const seen1 = y1 > lo && y1 < hi;
      const seen2 = bottom > lo2 && top < hi2;
      y1 = clamp(y1, lo, hi);
      y2 = clamp(y2, lo2, hi2);
      const X = (v: number) => (v - fr.left).toFixed(1);
      const Y = (v: number) => (v - fr.top).toFixed(1);
      const gx = xb - sheetRight;
      const d = `M${X(x0)},${Y(y1)} H${X(sheetRight)} C${X(sheetRight + gx * 0.55)},${Y(y1)} ${X(xb - gx * 0.55)},${Y(y2)} ${X(xb)},${Y(y2)}`;
      const miss = kind === "miss";
      group.current!.setAttribute("visibility", "visible");
      group.current!.setAttribute("opacity", seen1 && (seen2 || item) ? "1" : "0.35");
      group.current!.setAttribute("class", `trace-${kind}`);
      glow.current!.setAttribute("d", d);
      line.current!.setAttribute("d", d);
      line.current!.setAttribute("stroke-dasharray", miss ? "5 4" : "none");
      bar.current!.setAttribute(
        "d",
        !item && seen2 ? `M${X(xb)},${Y(clamp(top, lo2, hi2) + 2)} V${Y(clamp(bottom, lo2, hi2) - 2)}` : "",
      );
      dotA.current!.setAttribute("cx", X(x0));
      dotA.current!.setAttribute("cy", Y(y1));
      dotB.current!.setAttribute("cx", X(xb));
      dotB.current!.setAttribute("cy", Y(y2));
      dotB.current!.setAttribute("r", item ? "2.6" : "0");
      if ((from !== lastFrom || to !== lastTo) && !miss && !reduce?.matches && typeof (line.current as SVGPathElement & { getTotalLength?: unknown }).getTotalLength === "function") {
        const length = line.current!.getTotalLength();
        line.current!.style.transition = "none";
        line.current!.style.strokeDasharray = `${length}`;
        line.current!.style.strokeDashoffset = `${length}`;
        line.current!.getBoundingClientRect();
        line.current!.style.transition = "stroke-dashoffset .45s cubic-bezier(.2,.7,.2,1)";
        line.current!.style.strokeDashoffset = "0";
        window.setTimeout(() => {
          if (line.current) line.current.style.strokeDasharray = "";
        }, 480);
      }
      lastFrom = from;
      lastTo = to;
    };

    const queue = () => {
      if (!raf) raf = requestAnimationFrame(draw);
    };
    document.addEventListener("scroll", queue, true);
    window.addEventListener("resize", queue);
    const watch = new MutationObserver(queue);
    watch.observe(frame, { subtree: true, childList: true, attributes: true, attributeFilter: ["data-trace-from", "data-trace-to"] });
    document.fonts?.ready.then(queue);
    queue();
    return () => {
      cancelAnimationFrame(raf);
      document.removeEventListener("scroll", queue, true);
      window.removeEventListener("resize", queue);
      watch.disconnect();
    };
  }, []);

  return (
    <svg className="trace" ref={svg} aria-hidden="true" focusable="false">
      <g ref={group} visibility="hidden">
        <path ref={glow} className="trace-glow" fill="none" />
        <path ref={line} className="trace-line" fill="none" />
        <path ref={bar} className="trace-bar" fill="none" />
        <circle ref={dotA} className="trace-dot" r="2.6" />
        <circle ref={dotB} className="trace-dot" r="0" />
      </g>
    </svg>
  );
}
