// Hovering or focusing a citation shows its quoted words at once, before any click.
import { useLayoutEffect, useRef } from "react";
import { chipLabel } from "../lib/draft";
import { PEEK_ID, peekStore, hidePeek } from "../lib/peek";
import { useStore } from "../lib/store";
import { Icon } from "./Icon";

export function QuotePeek() {
  const peek = useStore(peekStore, (p) => p);
  const card = useRef<HTMLDivElement>(null);

  // Placed above the citation (below when there is no room), and kept with it as the page scrolls.
  useLayoutEffect(() => {
    const el = card.current;
    if (!el || !peek) return;
    let frame = 0;
    const place = () => {
      frame = 0;
      if (!peek.anchor.isConnected) return hidePeek();
      const a = peek.anchor.getBoundingClientRect();
      if (a.bottom < 0 || a.top > window.innerHeight) return hidePeek();
      const w = el.offsetWidth;
      const h = el.offsetHeight;
      const left = Math.max(8, Math.min(a.left - 8, window.innerWidth - w - 8));
      const above = a.top - h - 8;
      const top = above > 64 ? above : a.bottom + 8;
      el.style.transform = `translate(${Math.round(left)}px, ${Math.round(top)}px)`;
      el.style.visibility = "visible";
    };
    place();
    const follow = () => {
      if (!frame) frame = requestAnimationFrame(place);
    };
    document.addEventListener("scroll", follow, true);
    return () => {
      cancelAnimationFrame(frame);
      document.removeEventListener("scroll", follow, true);
    };
  }, [peek]);

  if (!peek) return <div id={PEEK_ID} hidden />;
  const verified = peek.citation.check === "verified";
  return (
    <div id={PEEK_ID} role="tooltip" ref={card} className={`peek${verified ? "" : " is-miss"}`} style={{ visibility: "hidden" }}>
      <p className="peek-head">
        <Icon name={verified ? "check" : "miss"} />
        <span>{verified ? "Found word for word" : "Not found in this section"}</span>
        <span className="peek-cite">{chipLabel(peek.citation)}</span>
      </p>
      <p className="peek-quote">
        {verified ? <mark className="lit">{peek.citation.quote}</mark> : <>“{peek.citation.quote}”</>}
      </p>
      {peek.qualifier && <p className="peek-note">Source: {peek.qualifier}</p>}
    </div>
  );
}
