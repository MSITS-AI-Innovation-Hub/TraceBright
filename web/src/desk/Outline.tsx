// The outline rail: the 12 sections, ticked as they are written, with the items open in each.
import { useEffect, useState, type CSSProperties, type RefObject } from "react";
import { Icon } from "../components/Icon";
import { href } from "../lib/router";
import { TEMPLATE } from "../lib/template";

/** The section whose heading was passed last while scrolling the sheet. */
export function useCurrentSection(wrap: RefObject<HTMLElement | null>, enabled = true): number | null {
  const [here, setHere] = useState<number | null>(null);
  useEffect(() => {
    const el = wrap.current;
    if (!el || !enabled) return;
    let frame = 0;
    const look = () => {
      frame = 0;
      const line = el.getBoundingClientRect().top + 120;
      let found: number | null = null;
      for (const sec of el.querySelectorAll<HTMLElement>(".sec.is-ready")) {
        if (sec.getBoundingClientRect().top <= line) found = Number(sec.dataset.section);
      }
      if (found === null) found = Number(el.querySelector<HTMLElement>(".sec.is-ready")?.dataset.section ?? NaN) || null;
      setHere(found);
    };
    const onScroll = () => {
      if (!frame) frame = requestAnimationFrame(look);
    };
    look();
    el.addEventListener("scroll", onScroll, { passive: true });
    return () => {
      el.removeEventListener("scroll", onScroll);
      cancelAnimationFrame(frame);
    };
  }, [wrap, enabled]);
  return here;
}

interface Props {
  ready: number[];
  /** Open items by section number. */
  open?: Map<number, number>;
  here: number | null;
  titles?: Map<number, string>;
  onJump: (n: number) => void;
  filter?: { value: "all" | "review"; toCheck: number; onChange: (v: "all" | "review") => void };
}

export function Outline({ ready, open, here, titles, onJump, filter }: Props) {
  return (
    <>
      <a className="rail-back" href={href({ page: "home" })}>
        <Icon name="back" />
        All drafts
      </a>
      <h2 className="visually-hidden">Sections</h2>
      <ol className="outline">
        {TEMPLATE.map((name, i) => {
          const n = i + 1;
          const done = ready.includes(n);
          const count = open?.get(n) ?? 0;
          return (
            // Named so a section's cell on the finished stage travels to its line here when the report opens.
            <li key={n} className={done ? "is-ready" : "is-ghost"} style={{ viewTransitionName: `sec-${n}` } as CSSProperties}>
              <a
                href={`#sec-${n}`}
                aria-current={here === n ? "location" : undefined}
                onClick={(e) => {
                  e.preventDefault();
                  onJump(n);
                }}
              >
                <span className="o-st" aria-hidden="true">
                  <Icon name="check" />
                </span>
                <span className="o-n num">{n}</span>
                <span className="o-t">
                  {titles?.get(n) ?? name}
                  <span className="visually-hidden">{done ? ", written" : ", not written yet"}</span>
                </span>
                {count > 0 ? (
                  <span className="o-c num" aria-label={`${count} open ${count === 1 ? "item" : "items"}`}>
                    <Icon name="flag" />
                    {count}
                  </span>
                ) : (
                  <span />
                )}
              </a>
            </li>
          );
        })}
      </ol>
      {filter && (
        <fieldset className="show-filter">
          <legend>Show</legend>
          <label className="radio-row">
            <input type="radio" name="show" checked={filter.value === "all"} onChange={() => filter.onChange("all")} />
            <span>All parts</span>
          </label>
          <label className="radio-row">
            <input type="radio" name="show" checked={filter.value === "review"} onChange={() => filter.onChange("review")} />
            <span>
              Only parts to check <span className="muted num">({filter.toCheck})</span>
            </span>
          </label>
        </fieldset>
      )}
    </>
  );
}

/** Scrolls the sheet so a section's heading sits near the top. */
export function jumpToSection(wrap: HTMLElement | null, n: number): void {
  const el = document.getElementById(`sec-${n}`);
  if (!wrap || !el) return;
  const top = el.getBoundingClientRect().top - wrap.getBoundingClientRect().top + wrap.scrollTop - 20;
  wrap.scrollTo({ top: Math.max(0, top), behavior: prefersReduced() ? "auto" : "smooth" });
  el.querySelector<HTMLElement>(".sec-h")?.focus({ preventScroll: true });
}

export function prefersReduced(): boolean {
  return typeof window !== "undefined" && Boolean(window.matchMedia?.("(prefers-reduced-motion: reduce)").matches);
}

/** Brings a part of the draft into view, about a quarter down the sheet, unless it is already well in view. */
export function revealBlock(wrap: HTMLElement | null, blockId: string, smooth = true): HTMLElement | null {
  const el = document.getElementById(`block-${blockId}`);
  if (!wrap || !el) return el;
  const w = wrap.getBoundingClientRect();
  const r = el.getBoundingClientRect();
  if (r.top >= w.top + 40 && r.bottom <= w.bottom - 60) return el;
  const top = wrap.scrollTop + r.top - w.top - Math.min(w.height * 0.28, 220);
  wrap.scrollTo({ top: Math.max(0, top), behavior: smooth && !prefersReduced() ? "smooth" : "auto" });
  return el;
}

/** Marks a part for a moment, so the eye finds it after a jump. */
export function flash(el: HTMLElement | null): void {
  if (!el) return;
  el.classList.remove("flash");
  void el.offsetWidth;
  el.classList.add("flash");
  window.setTimeout(() => el.classList.remove("flash"), 1600);
}
