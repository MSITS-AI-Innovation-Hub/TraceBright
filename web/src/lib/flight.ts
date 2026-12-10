// The request's move from the box into the document's opening line when a run starts. The ask screen notes
// where the words were; the watch screen moves a copy from there into place. Off under reduced motion.

interface Flight {
  text: string;
  /** Where the words sat in the box, on screen. */
  left: number;
  top: number;
  fontSize: number;
}

let pending: Flight | null = null;

export function noteFlight(box: HTMLTextAreaElement | null, text: string): void {
  if (!box) return;
  const r = box.getBoundingClientRect();
  const cs = getComputedStyle(box);
  pending = { text: `“${text.trim()}”`, left: r.left + parseFloat(cs.paddingLeft), top: r.top + parseFloat(cs.paddingTop), fontSize: parseFloat(cs.fontSize) };
}

/** Moves the request into `target` (the opening line) if the ask screen just sent it. */
export function land(target: HTMLElement | null, text: string): void {
  const flight = pending;
  pending = null;
  if (!flight || !target || flight.text !== text.trim()) return;
  if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches || typeof target.animate !== "function") return;
  const to = target.getBoundingClientRect();
  const size = parseFloat(getComputedStyle(target).fontSize) || 17;
  const ghost = target.cloneNode(true) as HTMLElement;
  ghost.removeAttribute("id");
  ghost.classList.add("is-flying");
  ghost.setAttribute("aria-hidden", "true");
  Object.assign(ghost.style, {
    position: "fixed",
    left: `${to.left}px`,
    top: `${to.top}px`,
    width: `${to.width}px`,
    margin: "0",
    zIndex: "30",
    pointerEvents: "none",
    transformOrigin: "0 0",
  });
  document.body.appendChild(ghost);
  const scale = flight.fontSize / size;
  const easing = "cubic-bezier(.2,.7,.2,1)";
  // The line stays hidden while its copy travels, and shows the moment the copy lands on it.
  target.style.opacity = "0";
  const done = () => {
    target.style.opacity = "";
    ghost.remove();
  };
  const move = ghost.animate(
    [
      { transform: `translate(${flight.left - to.left}px, ${flight.top - to.top}px) scale(${scale})`, opacity: 0.85 },
      { transform: "none", opacity: 1 },
    ],
    { duration: 280, easing },
  );
  move.onfinish = done;
  move.oncancel = done;
}
