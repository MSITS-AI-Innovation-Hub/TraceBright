// The one surface: the outline rail, the document sheet, and the light table, with the trace drawn
// across them. Every screen of a draft uses it, so moving from asking to watching to reviewing never
// changes the page's shape.
import { useLayoutEffect, useRef, type ReactNode, type RefObject } from "react";
import { QuotePeek } from "./QuotePeek";
import { Trace } from "./Trace";

const scrolls = new Map<string, number>();

interface Props {
  mode: "ask" | "watch" | "review" | "ended";
  rail: ReactNode;
  railLabel: string;
  sheet: ReactNode;
  light: ReactNode;
  lightLabel: string;
  /** Keeps the sheet's scroll when the same draft is shown by another screen (watching, then reviewing). */
  scrollKey?: string;
  sheetRef?: RefObject<HTMLElement | null>;
  lightRef?: RefObject<HTMLElement | null>;
}

export function Frame({ mode, rail, railLabel, sheet, light, lightLabel, scrollKey, sheetRef, lightRef }: Props) {
  const own = useRef<HTMLElement | null>(null);
  const wrap = sheetRef ?? own;

  useLayoutEffect(() => {
    const el = wrap.current;
    if (!el || !scrollKey) return;
    const kept = scrolls.get(scrollKey);
    if (kept) el.scrollTop = kept;
    return () => {
      scrolls.set(scrollKey, el.scrollTop);
    };
  }, [scrollKey, wrap]);

  return (
    <div className={`frame mode-${mode}`}>
      <nav className="rail" aria-label={railLabel}>
        {rail}
      </nav>
      <main className="sheet-wrap" id="main" tabIndex={0} aria-label="The document" ref={wrap} data-trace-box="sheet">
        {sheet}
        <QuotePeek />
      </main>
      <aside className="light" aria-label={lightLabel} ref={lightRef}>
        {light}
      </aside>
      <Trace />
    </div>
  );
}
