// Which report a finished draft opens in: Quotes beside (the default) or the classic report with the light table,
// chosen in Settings and remembered on this computer.
import { useSyncExternalStore } from "react";

const KEY = "tracebright.reportView";
const listeners = new Set<() => void>();

export function classicView(): boolean {
  return localStorage.getItem(KEY) === "classic";
}

export function setClassicView(on: boolean): void {
  if (on) localStorage.setItem(KEY, "classic");
  else localStorage.removeItem(KEY);
  for (const fn of listeners) fn();
}

const subscribe = (fn: () => void) => {
  listeners.add(fn);
  const other = (e: StorageEvent) => e.key === KEY && fn();
  window.addEventListener("storage", other);
  return () => {
    listeners.delete(fn);
    window.removeEventListener("storage", other);
  };
};

export function useClassicView(): boolean {
  return useSyncExternalStore(subscribe, classicView, () => false);
}
