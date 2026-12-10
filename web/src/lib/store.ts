// A tiny external store, so parts of the page can follow fast-changing data (the live run, the quote
// under the pointer) without re-rendering everything that holds them.
import { useRef, useSyncExternalStore } from "react";

export interface Store<T> {
  get(): T;
  set(next: T): void;
  subscribe(listener: () => void): () => void;
}

export function createStore<T>(initial: T): Store<T> {
  let value = initial;
  const listeners = new Set<() => void>();
  return {
    get: () => value,
    set(next) {
      if (Object.is(next, value)) return;
      value = next;
      for (const listener of Array.from(listeners)) listener();
    },
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
  };
}

/** Values equal when they are the same, or arrays and plain objects whose items are the same. */
export function shallowEqual(a: unknown, b: unknown): boolean {
  if (Object.is(a, b)) return true;
  if (typeof a !== "object" || typeof b !== "object" || a === null || b === null) return false;
  if (Array.isArray(a) !== Array.isArray(b)) return false;
  const ka = Object.keys(a as object);
  const kb = Object.keys(b as object);
  if (ka.length !== kb.length) return false;
  for (const k of ka) {
    if (!Object.is((a as Record<string, unknown>)[k], (b as Record<string, unknown>)[k])) return false;
  }
  return true;
}

/** The part of a store a component needs. The component renders again only when that part changes. */
export function useStore<T, S>(store: Store<T>, select: (value: T) => S, equal: (a: S, b: S) => boolean = shallowEqual): S {
  const cache = useRef<{ store: Store<T>; input: T; select: (value: T) => S; output: S } | null>(null);
  const read = () => {
    const input = store.get();
    const last = cache.current;
    if (last && last.store === store && last.input === input && last.select === select) return last.output;
    const output = select(input);
    if (last && last.store === store && equal(last.output, output)) {
      cache.current = { store, input, select, output: last.output };
      return last.output;
    }
    cache.current = { store, input, select, output };
    return output;
  };
  return useSyncExternalStore(store.subscribe, read, read);
}
