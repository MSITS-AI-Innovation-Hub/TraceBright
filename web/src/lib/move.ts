// A change of screen run as one continuous move where the browser can, and where motion is welcome: the parts
// that carry a view-transition name (the stage's columns, a section's cell and its line in the outline) travel
// from where they were to where they land. Anywhere else the change simply happens.
import { flushSync } from "react-dom";
import { navigate, type Route } from "./router";

type Doc = Document & { startViewTransition?: (cb: () => void | Promise<void>) => unknown };

const reduced = () => typeof window !== "undefined" && Boolean(window.matchMedia?.("(prefers-reduced-motion: reduce)").matches);
const able = () => typeof document !== "undefined" && Boolean((document as Doc).startViewTransition) && !reduced();

let settle: (() => void) | null = null;

/** A change made in React state, rendered at once inside the move. */
export function moveTo(change: () => void): void {
  if (!able()) {
    change();
    return;
  }
  (document as Doc).startViewTransition(() => flushSync(change));
}

/** A change of address; the screen that answers it calls `settleMove` once it has drawn the new state. */
export function moveToRoute(route: Route): void {
  if (!able()) {
    navigate(route);
    return;
  }
  (document as Doc).startViewTransition(
    () =>
      new Promise<void>((resolve) => {
        settle = resolve;
        navigate(route);
        setTimeout(resolve, 400);
      }),
  );
}

export function settleMove(): void {
  settle?.();
  settle = null;
}
