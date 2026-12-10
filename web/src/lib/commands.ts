// What the command menu (Ctrl or Cmd+K) offers: each part of the page adds its own while it is shown.
import { useEffect, useRef } from "react";

export interface Command {
  group: string;
  label: string;
  /** The key that does the same outside the menu, shown beside it. */
  keys?: string;
  run: () => void;
}

const sources = new Map<string, () => Command[]>();

export function useCommands(owner: string, make: () => Command[]): void {
  const latest = useRef(make);
  latest.current = make;
  useEffect(() => {
    sources.set(owner, () => latest.current());
    return () => {
      sources.delete(owner);
    };
  }, [owner]);
}

/** Groups in the order the menu lists them: what acts on the screen first, moving about last. */
const ORDER = ["This draft", "Go to section", "Move", "Go to"];

export function allCommands(): Command[] {
  const all = Array.from(sources.values()).flatMap((make) => make());
  const rank = (g: string) => (ORDER.includes(g) ? ORDER.indexOf(g) : ORDER.length);
  return all.map((c, i) => ({ c, i })).sort((a, b) => rank(a.c.group) - rank(b.c.group) || a.i - b.i).map(({ c }) => c);
}

export const OPEN_COMMANDS = "tracebright:commands";

export function openCommands(): void {
  window.dispatchEvent(new Event(OPEN_COMMANDS));
}
