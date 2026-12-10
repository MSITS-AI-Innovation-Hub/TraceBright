// Loading ahead: when the pointer rests on a link, a link takes the focus or a finger touches it, the screen it opens
// starts loading, its data and its code, so the click finds both there. After sign-in, once the page is idle, the
// few things every session needs are warmed the same way. Everything goes through the cache (lib/cache), so what is
// loaded ahead is what the screen then shows, and nothing is asked twice.
import { lazy, type ComponentType } from "react";
import type { Client } from "../api/client";
import type { RunSummary } from "../api/types";
import { loadReviewDesk } from "../desk/lazy";
import { cacheOf } from "./cache";
import { FINISHED, keepRun, keptRun, keys, startSession } from "./reads";
import { parseRoute, type Route } from "./router";
import { loadSection } from "./sections";
import { loadTimeline } from "./timelines";

const loaded = new Map<() => Promise<unknown>, unknown>();

/** A screen's code, remembered once it has arrived, so the screen can then be drawn at once (see `lazyScreen`). */
function code<M>(load: () => Promise<M>): () => Promise<M> {
  const once = (): Promise<M> => {
    const found = loaded.get(once);
    if (found) return Promise.resolve(found as M);
    return load().then((m) => {
      loaded.set(once, m);
      return m;
    });
  };
  return once;
}

/** The code of each screen, as App loads it: the same modules, so the same files. */
export const screens = {
  procedures: code(() => import("../pages/Procedures")),
  drafts: code(() => import("../pages/Drafts")),
  library: code(() => import("../pages/Library")),
  lessons: code(() => import("../pages/Lessons")),
  methodology: code(() => import("../pages/Methodology")),
  settings: code(() => import("../pages/Settings")),
  check: code(() => import("../pages/Preflight")),
  run: code(() => import("../desk/RunDesk")),
  replay: code(() => import("../desk/ReplayDesk")),
};

/** A screen for React.lazy that, once its code has arrived, is drawn in the same turn, never waiting on a placeholder
 * (React holds a placeholder at least 300 ms once shown). Before then it loads as any lazy screen does. */
export function lazyScreen<M, P extends object>(load: () => Promise<M>, pick: (m: M) => ComponentType<P>) {
  return lazy(() => {
    const found = loaded.get(load) as M | undefined;
    if (found) {
      const module = { default: pick(found) };
      return { then: (done: (m: typeof module) => unknown) => Promise.resolve(done(module)) } as unknown as Promise<typeof module>;
    }
    return load().then((m) => ({ default: pick(m) }));
  });
}

const asked = new Map<string, number>();
/** Each thing is loaded ahead at most once every few seconds, however often the pointer passes over it. */
const AGAIN_MS = 4000;

function once(key: string, load: () => unknown): void {
  const now = Date.now();
  if (now - (asked.get(key) ?? -Infinity) < AGAIN_MS) return;
  asked.set(key, now);
  try {
    const answer = load();
    if (answer instanceof Promise) answer.catch(() => {});
  } catch {
    // Loading ahead never gets in the way.
  }
}

/** A finished run's view, kept; a run still being written is left to its own screen, which follows it live. */
function aheadRun(client: Client, runId: string): Promise<void> {
  const cache = cacheOf(client);
  const row = cache.value<RunSummary[]>(keys.runs())?.find((r) => r.run_id === runId);
  const running = row ? !FINISHED.has(row.state) : false;
  if (running || cache.isAsking(keys.run(runId))) return Promise.resolve();
  if (keptRun(client, runId) && cache.isFresh(keys.run(runId))) return Promise.resolve();
  let done: Promise<void> = Promise.resolve();
  once(`run:${runId}`, () => {
    done = client.getRun(runId).then(
      (view) => keepRun(client, view),
      () => {},
    );
    return done;
  });
  return done;
}

/** How many of the newest finished drafts are loaded ahead once the page is idle: the home page's cards. */
export const AHEAD_DRAFTS = 3;

/** Start loading what `route` shows. */
export function aheadOf(client: Client, route: Route): void {
  const cache = cacheOf(client);
  const list = <T>(key: string, ask: () => Promise<T>) => once(key, () => cache.load(key, ask, { whenStale: true }));
  switch (route.page) {
    case "home":
      list(keys.runs(), () => client.listRuns());
      list(keys.modes, () => client.getModes());
      return;
    case "procedures":
      once("screen:procedures", screens.procedures);
      list(keys.procedures, () => client.getProcedures());
      list(keys.modes, () => client.getModes());
      return;
    case "drafts":
      once("screen:drafts", screens.drafts);
      list(keys.runs(), () => client.listRuns());
      list(keys.procedures, () => client.getProcedures());
      return;
    case "library":
      once("screen:library", screens.library);
      list(keys.library, () => client.getLibrary());
      if (route.source) list(keys.source(route.source), () => client.getLibrarySource(route.source!));
      if (route.source && route.section) once(`section:${route.source}#${route.section}`, () => loadSection(client, `${route.source}#${route.section}`));
      return;
    case "lessons":
      once("screen:lessons", screens.lessons);
      list(keys.lessons, () => client.getLessons());
      list(keys.runs(true), () => client.listRuns({ archived: true }));
      return;
    case "methodology":
      once("screen:methodology", screens.methodology);
      list(keys.library, () => client.getLibrary());
      return;
    case "settings":
      once("screen:settings", screens.settings);
      list(keys.settings, () => client.getSettings());
      return;
    case "check":
      once("screen:check", screens.check);
      return;
    case "run":
    case "made":
      once("screen:run", screens.run);
      once("screen:report", loadReviewDesk);
      void aheadRun(client, route.runId);
      return;
    case "replay":
      once("screen:run", screens.run);
      once("screen:replay", screens.replay);
      once(`timeline:${route.runId}`, () => loadTimeline(client, route.runId));
      void aheadRun(client, route.runId);
      return;
  }
}

/** A key named on an element (`data-ahead="history:case-review"`), for what a button opens. */
export function aheadKey(client: Client, key: string): void {
  const cache = cacheOf(client);
  const [kind, id] = [key.slice(0, key.indexOf(":")), key.slice(key.indexOf(":") + 1)];
  if (kind === "history" && id) once(key, () => cache.load(key, () => client.getHistory(id), { whenStale: true }));
  if (kind === "source" && id) once(key, () => cache.load(key, () => client.getLibrarySource(id), { whenStale: true }));
}

/** Follow the pointer, the focus and touches over the whole page: a link to a screen, or an element that names what
 * it opens, starts loading it. Returns the way to stop. */
export function followLinks(client: Client): () => void {
  const look = (event: Event) => {
    const target = event.target instanceof Element ? event.target : null;
    if (!target) return;
    const named = target.closest<HTMLElement>("[data-ahead]");
    if (named?.dataset.ahead) aheadKey(client, named.dataset.ahead);
    const link = target.closest<HTMLAnchorElement>("a[href^='#/']");
    if (link) aheadOf(client, parseRoute(link.getAttribute("href") ?? ""));
  };
  const events = ["pointerover", "focusin", "touchstart"] as const;
  for (const name of events) document.addEventListener(name, look, { passive: true, capture: true });
  return () => {
    for (const name of events) document.removeEventListener(name, look, { capture: true });
  };
}

/** The code of the screen at `route`, so the first paint draws it whole rather than a placeholder first (a
 * placeholder, once shown, is held at least 300 ms). Resolves when it has arrived, or failed. */
export function screenFor(route: Route): Promise<unknown> {
  const load =
    route.page === "run" || route.page === "made"
      ? () => Promise.all([screens.run(), loadReviewDesk()])
      : route.page === "replay"
        ? () => Promise.all([screens.run(), screens.replay()])
        : route.page === "home"
          ? null
          : screens[route.page];
  return load ? load().catch(() => null) : Promise.resolve();
}

/** At once after sign-in: the code of a draft's screens, the ones a person opens most, while the home page draws. */
export function warmDraftScreens(): void {
  once("screen:run", screens.run);
  once("screen:report", loadReviewDesk);
}

/** Once the page is idle after sign-in: the code of every screen, and the library every session shows somewhere. */
export function warmWhenIdle(client: Client): void {
  const later = (fn: () => void) =>
    "requestIdleCallback" in window
      ? (window as Window & { requestIdleCallback: (f: () => void, o?: { timeout: number }) => void }).requestIdleCallback(fn, { timeout: 800 })
      : setTimeout(fn, 1200);
  later(() => {
    once("screen:run", screens.run);
    once("screen:report", loadReviewDesk);
    for (const [name, load] of Object.entries(screens)) once(`screen:${name}`, load);
    void import("../components/CommandMenuPanel");
    // Then, one after another so they wake no second instance of the API: the library, and the newest finished
    // drafts (the home page's cards), each kept so it opens at once.
    void (async () => {
      await startSession(client);
      await cacheOf(client).load(keys.library, () => client.getLibrary(), { whenStale: true }).catch(() => null);
      const newest = (cacheOf(client).value<RunSummary[]>(keys.runs()) ?? []).filter((r) => r.state === "ready" || r.state === "finalized");
      for (const run of newest.slice(0, AHEAD_DRAFTS)) if (!keptRun(client, run.run_id)) await aheadRun(client, run.run_id);
    })();
  });
}

/** For tests: load ahead again at once. */
export function forgetAhead(): void {
  asked.clear();
}
