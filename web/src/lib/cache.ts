// The one place the page keeps what it has read from the server. What it has is shown at once (from memory, else from
// this computer's storage), then asked for again quietly, and the screen changes only when the answer did. The page
// updates it itself after its own writes (archive, finalize, save, the models setting, starting a draft), so a screen
// never waits to be told what the page has just done.
//
// Each kind of answer has a time it counts as fresh (it is not asked again within it) and a place it is kept beyond
// memory: this computer (lists that are needed on every visit), this tab only (anything that can hold MDRS text: a
// draft, a section's words, lessons), or memory alone. Stored copies are kept per access key, at most seven days, and
// all of them go when the key is cleared. A draft still being written is never kept (see hooks/useLiveRun).
import { useCallback, useEffect, useRef, useSyncExternalStore } from "react";
import type { Client } from "../api/client";

export type Keep = "memory" | "session" | "local";

export interface Kind {
  /** Milliseconds an answer counts as fresh: within them it is not asked for again. */
  fresh: number;
  keep: Keep;
  /** At most this many of the kind in storage; the ones used longest ago go first. */
  most?: number;
}

const SECOND = 1000;
const MINUTE = 60 * SECOND;

/** What each kind of answer is, by the first part of its key ("run:{id}" is a run). */
export const KINDS: Record<string, Kind> = {
  modes: { fresh: MINUTE, keep: "local" },
  settings: { fresh: 30 * SECOND, keep: "local" },
  models: { fresh: MINUTE, keep: "local" },
  // Lists that change with staff actions: asked again on every visit after a few seconds.
  procedures: { fresh: 3 * SECOND, keep: "local" },
  runs: { fresh: 3 * SECOND, keep: "local" },
  "runs-all": { fresh: 3 * SECOND, keep: "session" },
  history: { fresh: 3 * SECOND, keep: "local", most: 20 },
  lessons: { fresh: 3 * SECOND, keep: "session" },
  // The library changes only when it is rebuilt.
  library: { fresh: 10 * MINUTE, keep: "local" },
  source: { fresh: 60 * MINUTE, keep: "local", most: 24 },
  section: { fresh: 60 * MINUTE, keep: "session", most: 80 },
  // A finished draft: shown at once, always asked again on opening.
  run: { fresh: 0, keep: "session", most: 4 },
  // A finished run's timeline never changes.
  timeline: { fresh: Infinity, keep: "memory" },
};

const PLAIN: Kind = { fresh: 0, keep: "memory" };
export const kindOf = (key: string): Kind => KINDS[key.split(":")[0]] ?? PLAIN;

/** Stored copies are dropped after this, whatever they are. */
export const KEEP_MS = 7 * 24 * 60 * MINUTE;
export const PREFIX = "tracebright.cache.";
const KEY_NAME = "tracebright.key";

interface Entry {
  value: unknown;
  /** The answer as JSON, to tell whether a new answer differs. */
  text: string;
  /** When the server last gave this answer (this computer's clock). */
  at: number;
  /** The page has said it may be out of date (after its own write): still shown, asked for again when wanted. */
  stale?: boolean;
}

type Listener = () => void;

/** A short name for the access key, so each key's copies are kept apart. Not a secret: the key is kept beside it. */
export function nameOfKey(key: string): string {
  let h1 = 0xdeadbeef ^ key.length;
  let h2 = 0x41c6ce57 ^ key.length;
  for (let i = 0; i < key.length; i++) {
    const c = key.charCodeAt(i);
    h1 = Math.imul(h1 ^ c, 2654435761);
    h2 = Math.imul(h2 ^ c, 1597334677);
  }
  h1 = Math.imul(h1 ^ (h1 >>> 16), 2246822507) ^ Math.imul(h2 ^ (h2 >>> 13), 3266489909);
  h2 = Math.imul(h2 ^ (h2 >>> 16), 2246822507) ^ Math.imul(h1 ^ (h1 >>> 13), 3266489909);
  return (4294967296 * (2097151 & h2) + (h1 >>> 0)).toString(36);
}

function storageOf(keep: Keep): Storage | null {
  try {
    return keep === "local" ? window.localStorage : keep === "session" ? window.sessionStorage : null;
  } catch {
    return null;
  }
}

/** Every stored copy of every key, on this computer and in this tab. */
function storedKeys(storage: Storage): string[] {
  const keys: string[] = [];
  for (let i = 0; i < storage.length; i++) {
    const key = storage.key(i);
    if (key?.startsWith(PREFIX)) keys.push(key);
  }
  return keys;
}

/** A stored copy is its time (negative once said to be out of date), a new line, and the answer as JSON. */
function readStored(raw: string | null): { at: number; stale: boolean; text: string } | null {
  if (!raw) return null;
  const cut = raw.indexOf("\n");
  const at = Number(raw.slice(0, cut));
  return cut > 0 && Number.isFinite(at) ? { at: Math.abs(at), stale: at < 0, text: raw.slice(cut + 1) } : null;
}

export class Cache {
  private entries = new Map<string, Entry>();
  private asking = new Map<string, Promise<unknown>>();
  private failures = new Map<string, Error>();
  private listeners = new Map<string, Set<Listener>>();
  /** Bumped on every change, for useSyncExternalStore. */
  private versions = new Map<string, number>();

  constructor(private now: () => number = Date.now) {}

  private storageKey(key: string): string | null {
    const access = localStorage.getItem(KEY_NAME);
    return access ? `${PREFIX}${nameOfKey(access)}.${key}` : null;
  }

  private notify(key: string): void {
    this.versions.set(key, (this.versions.get(key) ?? 0) + 1);
    for (const listener of Array.from(this.listeners.get(key) ?? [])) listener();
  }

  private store(key: string, entry: Entry): void {
    const kind = kindOf(key);
    const storage = storageOf(kind.keep);
    const name = this.storageKey(key);
    if (!storage || !name) return;
    const raw = `${entry.stale ? -entry.at : entry.at}\n${entry.text}`;
    try {
      storage.setItem(name, raw);
    } catch {
      // Full: make room by dropping the oldest copies, then try once more; else this one stays in memory only.
      this.evict(storage);
      try {
        storage.setItem(name, raw);
      } catch {
        return;
      }
    }
    if (kind.most) this.trim(storage, `${name.slice(0, name.length - key.length)}${key.split(":")[0]}:`, kind.most);
  }

  /** Keep at most `most` copies under the prefix: the ones answered longest ago go. */
  private trim(storage: Storage, prefix: string, most: number): void {
    const found = storedKeys(storage)
      .filter((k) => k.startsWith(prefix))
      .map((k) => ({ k, at: readStored(storage.getItem(k))?.at ?? 0 }));
    if (found.length <= most) return;
    found.sort((a, b) => a.at - b.at);
    for (const { k } of found.slice(0, found.length - most)) storage.removeItem(k);
  }

  /** Drop half the stored copies, the oldest first, to make room. */
  private evict(storage: Storage): void {
    const found = storedKeys(storage).map((k) => ({ k, at: readStored(storage.getItem(k))?.at ?? 0 }));
    found.sort((a, b) => a.at - b.at);
    for (const { k } of found.slice(0, Math.ceil(found.length / 2))) storage.removeItem(k);
  }

  /** What is kept for the key, from memory or else storage; undefined when nothing is. */
  peek(key: string): Entry | undefined {
    const held = this.entries.get(key);
    if (held) return held;
    const kind = kindOf(key);
    const storage = storageOf(kind.keep);
    const name = this.storageKey(key);
    if (!storage || !name) return undefined;
    const stored = readStored(storage.getItem(name));
    if (!stored) return undefined;
    if (this.now() - stored.at > KEEP_MS) {
      storage.removeItem(name);
      return undefined;
    }
    try {
      const entry: Entry = { value: JSON.parse(stored.text), text: stored.text, at: stored.at, stale: stored.stale };
      this.entries.set(key, entry);
      return entry;
    } catch {
      storage.removeItem(name);
      return undefined;
    }
  }

  /** The value kept for the key, or undefined. */
  value<T>(key: string): T | undefined {
    return this.peek(key)?.value as T | undefined;
  }

  isFresh(key: string): boolean {
    const entry = this.peek(key);
    return Boolean(entry) && !entry!.stale && this.now() - entry!.at < kindOf(key).fresh;
  }

  /** Being asked for now. */
  isAsking(key: string): boolean {
    return this.asking.has(key);
  }

  /** Keep a new answer from the server. Equal to what was kept, nothing changes but its time. */
  put<T>(key: string, value: T, at = this.now()): T {
    const text = JSON.stringify(value);
    const held = this.peek(key);
    if (held && held.text === text) {
      held.at = at;
      if (held.stale) {
        held.stale = false;
        this.notify(key);
      }
      this.store(key, held);
      return held.value as T;
    }
    const entry: Entry = { value, text, at };
    this.entries.set(key, entry);
    this.store(key, entry);
    this.notify(key);
    return value;
  }

  /** Change what is kept after the page's own write, and ask the server again when it is next wanted. */
  update<T>(key: string, change: (value: T) => T): void {
    const held = this.peek(key);
    if (!held) return;
    const value = change(held.value as T);
    const text = JSON.stringify(value);
    if (text === held.text) return;
    const entry: Entry = { value, text, at: held.at, stale: true };
    this.entries.set(key, entry);
    this.store(key, entry);
    this.notify(key);
  }

  /** Say that what is kept may be out of date: it is still shown, and asked for again at once by any screen
   * showing it. `key` may end with ":" for every key of a kind. */
  invalidate(key: string): void {
    const keys = key.endsWith(":") ? [...this.entries.keys()].filter((k) => k.startsWith(key)) : [key];
    for (const k of keys) {
      const held = this.peek(k);
      if (!held || held.stale) continue;
      held.stale = true;
      this.store(k, held);
      this.notify(k);
    }
  }

  /** Forget one key. */
  drop(key: string): void {
    this.entries.delete(key);
    const name = this.storageKey(key);
    const storage = storageOf(kindOf(key).keep);
    if (name && storage) storage.removeItem(name);
    this.notify(key);
  }

  /** Ask the server, once at a time for each key, and keep the answer. With `whenStale`, an answer still fresh is
   * given without asking. A failure keeps what was there. */
  load<T>(key: string, ask: () => Promise<T>, { whenStale = false } = {}): Promise<T> {
    if (whenStale && this.isFresh(key)) return Promise.resolve(this.value<T>(key) as T);
    const going = this.asking.get(key);
    if (going) return going as Promise<T>;
    if (this.failures.delete(key)) this.notify(key);
    const answer = ask().then(
      (value) => {
        this.asking.delete(key);
        return this.put(key, value);
      },
      (error: Error) => {
        this.asking.delete(key);
        this.failures.set(key, error);
        this.notify(key);
        throw error;
      },
    );
    this.asking.set(key, answer);
    return answer;
  }

  /** Why the last ask for the key failed, until the next ask. */
  failure(key: string): Error | null {
    return this.failures.get(key) ?? null;
  }

  /** Join an answer already on its way for the key (one request that answers several keys, as /start does). */
  joining<T>(key: string, answer: Promise<T>): void {
    if (this.asking.has(key)) {
      answer.catch(() => {});
      return;
    }
    const kept = answer.finally(() => {
      if (this.asking.get(key) === kept) this.asking.delete(key);
    });
    kept.catch(() => {});
    this.asking.set(key, kept);
  }

  subscribe(key: string, listener: Listener): () => void {
    let set = this.listeners.get(key);
    if (!set) this.listeners.set(key, (set = new Set()));
    set.add(listener);
    return () => set!.delete(listener);
  }

  version(key: string): number {
    return this.versions.get(key) ?? 0;
  }

  /** Forget everything in memory. */
  clear(): void {
    this.entries.clear();
    this.asking.clear();
    this.failures.clear();
    for (const key of [...this.listeners.keys()]) this.notify(key);
  }
}

const caches = new WeakMap<Client, Cache>();
const every = new Set<WeakRef<Cache>>();

/** The client's cache: one for the page, one for each test's client. */
export function cacheOf(client: Client): Cache {
  let cache = caches.get(client);
  if (!cache) {
    cache = new Cache();
    caches.set(client, cache);
    every.add(new WeakRef(cache));
  }
  return cache;
}

/** Forget everything kept, in memory and in storage, for every key: the access key has been cleared or changed. */
export function forgetCache(): void {
  for (const ref of Array.from(every)) {
    const cache = ref.deref();
    if (cache) cache.clear();
    else every.delete(ref);
  }
  for (const keep of ["local", "session"] as const) {
    const storage = storageOf(keep);
    if (storage) for (const key of storedKeys(storage)) storage.removeItem(key);
  }
}

export interface Cached<T> {
  data: T | null;
  error: Error | null;
  /** Nothing to show yet, and it is being asked for. */
  loading: boolean;
  /** Ask the server again now. */
  reload: () => void;
  /** Keep a value the page made itself (after its own write). */
  setData: (value: T) => void;
}

/** What the cache holds for `key` at once, asked for again quietly when it is not fresh (`always`: on every mount),
 * and kept up to date while the screen shows it. `key` null asks nothing. */
export function useCached<T>(client: Client, key: string | null, ask: () => Promise<T>, { always = false } = {}): Cached<T> {
  const cache = cacheOf(client);
  const asking = useRef(ask);
  asking.current = ask;
  const subscribe = useCallback((fn: Listener) => (key ? cache.subscribe(key, fn) : () => {}), [cache, key]);
  const snapshot = useCallback(() => (key ? cache.version(key) : -1), [cache, key]);
  useSyncExternalStore(subscribe, snapshot, snapshot);

  const fetchNow = useCallback(
    (force: boolean) => {
      if (key) cache.load(key, () => asking.current(), { whenStale: !force }).catch(() => {});
    },
    [cache, key],
  );

  // On mount and when the key changes: asked again unless fresh (or always, when asked to).
  useEffect(() => fetchNow(always), [always, fetchNow]);
  // Said to be out of date (after the page's own write) while shown: asked again.
  const entry = key ? cache.peek(key) : undefined;
  const outOfDate = Boolean(entry?.stale);
  useEffect(() => {
    if (outOfDate && key && !cache.isAsking(key)) fetchNow(true);
  }, [outOfDate, key, cache, fetchNow]);

  const data = (entry?.value as T | undefined) ?? null;
  const error = key ? cache.failure(key) : null;
  return {
    data,
    error,
    loading: data === null && Boolean(key) && error === null,
    reload: () => fetchNow(true),
    setData: (value: T) => {
      if (key) cache.put(key, value);
    },
  };
}
