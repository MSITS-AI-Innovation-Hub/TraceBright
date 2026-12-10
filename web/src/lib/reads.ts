// Every read the page keeps (lib/cache): its key, and how it is asked for. The start of a session asks for what the
// first screen and the side menu need in one request (GET /start); a link's load-ahead and the screens themselves
// ask for the rest the same way, so whichever asks first, the others are answered from what it brought.
import { ApiError, type Client } from "../api/client";
import type { Draft, Procedures, ProcedureRun, RunState, RunSummary, RunView, StartAnswer, StartRunInput } from "../api/types";
import { cacheOf, type Cache } from "./cache";

export const keys = {
  modes: "modes",
  settings: "settings",
  models: "models",
  procedures: "procedures",
  /** The newest drafts without the archived ones; with them (`all`), for Show archived and the lessons' dates. */
  runs: (all = false) => (all ? "runs-all" : "runs"),
  history: (procedureId: string) => `history:${procedureId}`,
  lessons: "lessons",
  library: "library",
  source: (sourceId: string) => `source:${sourceId}`,
  section: (ref: string, runId?: string) => `section:${ref}${runId ? `|${runId}` : ""}`,
  run: (runId: string) => `run:${runId}`,
  timeline: (runId: string) => `timeline:${runId}`,
} as const;

const FINISHED: ReadonlySet<RunState> = new Set<RunState>(["ready", "finalized", "failed"]);

/** A run's view may be kept once it has finished: never while it is being written. */
export function keepable(view: RunView | null | undefined): view is RunView {
  if (!view) return false;
  const state = view.status.state;
  return state === "failed" || ((state === "ready" || state === "finalized") && view.draft !== null);
}

/** Keep a run's view if it has finished; a run still being written is never kept. */
export function keepRun(client: Client, view: RunView): void {
  if (keepable(view)) cacheOf(client).put(keys.run(view.status.run_id), view);
}

/** A finished run's view as kept, or null. */
export function keptRun(client: Client, runId: string): RunView | null {
  const view = cacheOf(client).value<RunView>(keys.run(runId));
  return keepable(view) ? view : null;
}

const started = new WeakMap<Client, Promise<StartAnswer | null>>();

/** The start of a session: one request for the modes, the settings, the models, the board and the drafts. Every
 * screen that asks for one of them meanwhile waits for it; a part the server could not give (or a server without
 * /start) is asked for on its own. Once a session. */
export function startSession(client: Client, given?: Promise<StartAnswer | null>): Promise<void> {
  const cache = cacheOf(client);
  let answer = started.get(client);
  if (!answer) {
    answer = given ?? client.getStart().catch(() => null);
    started.set(client, answer);
    const part = <K extends keyof StartAnswer>(name: K, key: string, own: () => Promise<NonNullable<StartAnswer[K]>>) => {
      if (cache.isAsking(key) || cache.isFresh(key)) return; // already on its way, or just brought
      cache.joining(
        key,
        answer!.then((a) => (a && a[name] != null ? cache.put(key, a[name]) : own().then((value) => cache.put(key, value)))),
      );
    };
    part("modes", keys.modes, () => client.getModes());
    part("settings", keys.settings, () => client.getSettings());
    part("models", keys.models, () => client.getModels());
    part("procedures", keys.procedures, () => client.getProcedures());
    part("runs", keys.runs(), () => client.listRuns());
  }
  return answer.then(() => {});
}

/** Sign in: the access key is checked by the start of the session itself, which brings the first screen in the same
 * request. A refused key, or a server that cannot be reached, throws as any request does; a server without /start
 * checks the key with the models, as before. */
export async function signIn(client: Client): Promise<void> {
  const cache = cacheOf(client);
  let answer: StartAnswer | null;
  try {
    answer = await client.getStart();
  } catch (error) {
    if (!(error instanceof ApiError) || error.status !== 404) throw error;
    cache.put(keys.models, await client.getModels());
    answer = null; // no /start here: the rest is asked for part by part
  }
  started.delete(client);
  await startSession(client, Promise.resolve(answer));
}

/** For tests: forget that the session was started. */
export function resetSession(client: Client): void {
  started.delete(client);
}

// -- after the page's own writes ----------------------------------------------------------------------------

const byNewest = (rows: RunSummary[]) => [...rows].sort((a, b) => b.started.localeCompare(a.started));

/** A draft archived or brought back: the lists change at once, the board and histories are asked again. */
export function afterArchive(client: Client, runId: string, archived: boolean): void {
  const cache = cacheOf(client);
  const all = cache.value<RunSummary[]>(keys.runs(true));
  const row = all?.find((r) => r.run_id === runId) ?? cache.value<RunSummary[]>(keys.runs())?.find((r) => r.run_id === runId);
  cache.update<RunSummary[]>(keys.runs(true), (rows) => rows.map((r) => (r.run_id === runId ? { ...r, archived } : r)));
  cache.update<RunSummary[]>(keys.runs(), (rows) =>
    archived ? rows.filter((r) => r.run_id !== runId) : row && !rows.some((r) => r.run_id === runId) ? byNewest([...rows, { ...row, archived }]) : rows,
  );
  changedBoard(cache);
}

/** A draft finalized: its row says so at once; the board, the histories and the lessons are asked again. */
export function afterFinalize(client: Client, runId: string, finalized: string): void {
  const cache = cacheOf(client);
  const mark = (rows: RunSummary[]) => rows.map((r) => (r.run_id === runId ? { ...r, state: "finalized" as const, updated: finalized } : r));
  cache.update(keys.runs(), mark);
  cache.update(keys.runs(true), mark);
  changedBoard(cache);
  cache.invalidate(keys.lessons);
}

/** A draft saved, as the server checked it: kept as what the draft now is, and what it has open is what the rows
 * say, at once. */
export function afterSave(client: Client, runId: string, draft: Draft): void {
  const cache = cacheOf(client);
  const view = keptRun(client, runId);
  if (view && view.status.state === "ready") keepRun(client, { ...view, draft });
  const open = draft.flags.filter((f) => !f.resolved).length;
  const count = (rows: RunSummary[]) => rows.map((r) => (r.run_id === runId && r.open_flags !== open ? { ...r, open_flags: open } : r));
  cache.update(keys.runs(), count);
  cache.update(keys.runs(true), count);
  if (cache.value(keys.procedures)) cache.invalidate(keys.procedures);
}

/** The row of a draft just started, as the drafts list will give it. */
export function startedRow(runId: string, input: StartRunInput): RunSummary {
  const now = new Date().toISOString();
  return {
    run_id: runId,
    request: input.request.trim(),
    title: null,
    state: "queued",
    open_flags: 0,
    model: input.model ?? null,
    mode: input.model ? null : (input.mode ?? null),
    procedure_id: input.procedure_id ?? null,
    archived: false,
    started: now,
    updated: now,
  };
}

/** A draft started: it is in the lists at once, drafting; the board and its procedure's history are asked again. */
export function afterStart(client: Client, row: RunSummary): void {
  const cache = cacheOf(client);
  const add = (rows: RunSummary[]) => (rows.some((r) => r.run_id === row.run_id) ? rows : byNewest([row, ...rows]));
  cache.update(keys.runs(), add);
  cache.update(keys.runs(true), add);
  // Its procedure shows it drafting at once: beside the current version, or as what the row shows.
  const drafting: ProcedureRun = { run_id: row.run_id, state: row.state, title: null, open_flags: 0, updated: row.updated, finalized: null };
  if (row.procedure_id) {
    cache.update<Procedures>(keys.procedures, (board) => ({
      divisions: board.divisions.map((d) => ({
        ...d,
        procedures: d.procedures.map((p) =>
          p.procedure_id !== row.procedure_id ? p : p.current ? { ...p, draft: drafting } : { ...p, run: drafting, draft: null },
        ),
      })),
    }));
  }
  changedBoard(cache);
}

/** The models setting changed: the modes and the models in force change with it. */
export function afterSettings(client: Client): void {
  const cache = cacheOf(client);
  cache.invalidate(keys.modes);
  cache.invalidate(keys.models);
}

function changedBoard(cache: Cache): void {
  cache.invalidate(keys.procedures);
  cache.invalidate("history:");
}

export { FINISHED };
