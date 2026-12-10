// The side menu: open, or a narrow rail of icons. It starts as the rail on the working screens (the run screen, a
// replay, the report), which need the width, and open on the other pages; a person's own choice is remembered on this
// computer for each of the two kinds of screen. Below 1100 px wide (and at 150% zoom) it is always the rail, and
// opening it lays it over the page as a drawer.
import { useSyncExternalStore } from "react";

export type MenuKind = "working" | "pages";

const KEYS: Record<MenuKind, string> = { working: "tracebright.menu.working", pages: "tracebright.menu.pages" };
const listeners = new Set<() => void>();

export const NARROW = "(max-width: 1099px)";

/** Open unless a person chose the rail; on the working screens, the rail unless a person chose it open. */
export function menuOpen(kind: MenuKind): boolean {
  const kept = localStorage.getItem(KEYS[kind]);
  if (kept === "open") return true;
  if (kept === "rail") return false;
  return kind === "pages";
}

export function rememberMenu(kind: MenuKind, open: boolean): void {
  localStorage.setItem(KEYS[kind], open ? "open" : "rail");
  for (const fn of listeners) fn();
}

const subscribe = (fn: () => void) => {
  listeners.add(fn);
  const other = (e: StorageEvent) => (e.key === KEYS.working || e.key === KEYS.pages) && fn();
  window.addEventListener("storage", other);
  return () => {
    listeners.delete(fn);
    window.removeEventListener("storage", other);
  };
};

export function useMenuOpen(kind: MenuKind): boolean {
  return useSyncExternalStore(
    subscribe,
    () => menuOpen(kind),
    () => kind === "pages",
  );
}

function subscribeWidth(fn: () => void) {
  if (typeof window.matchMedia !== "function") return () => {};
  const query = window.matchMedia(NARROW);
  query.addEventListener("change", fn);
  return () => query.removeEventListener("change", fn);
}

/** Below 1100 px wide the menu is the rail, and opens over the page. */
export function useNarrow(): boolean {
  return useSyncExternalStore(
    subscribeWidth,
    () => typeof window.matchMedia === "function" && window.matchMedia(NARROW).matches,
    () => false,
  );
}
