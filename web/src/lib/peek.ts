// The quoted words of the citation under the pointer or the keyboard, shown at once.
import type { Citation } from "../api/types";
import { createStore } from "./store";

export interface Peek {
  anchor: HTMLElement;
  citation: Citation;
  /** The source's status in words, when it is not in force: "2013 edition", "synthetic". */
  qualifier: string;
}

export const peekStore = createStore<Peek | null>(null);
export const PEEK_ID = "quote-peek";

export function showPeek(anchor: HTMLElement, citation: Citation, qualifier = ""): void {
  const current = peekStore.get();
  if (current?.anchor === anchor) return;
  current?.anchor.removeAttribute("aria-describedby");
  anchor.setAttribute("aria-describedby", PEEK_ID);
  peekStore.set({ anchor, citation, qualifier });
}

export function hidePeek(anchor?: HTMLElement): void {
  const current = peekStore.get();
  if (!current || (anchor && current.anchor !== anchor)) return;
  current.anchor.removeAttribute("aria-describedby");
  peekStore.set(null);
}
