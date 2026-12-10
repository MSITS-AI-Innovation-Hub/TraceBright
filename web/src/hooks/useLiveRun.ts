import { useCallback, useEffect, useMemo } from "react";
import { ApiError, KeyRejected } from "../api/client";
import { useClient } from "../api/context";
import type { Activity, RunStatus, RunView } from "../api/types";
import { keepRun, keptRun } from "../lib/reads";
import { createStore, type Store } from "../lib/store";

/** How often the page asks for a working run's status. The status answer is cheap by contract. */
export const POLL_MS = 1000;
const MAX_WAIT_MS = 8000;

export interface LiveRun {
  view: RunView | null;
  /** Set when the run cannot be opened (it does not exist). */
  error: string | null;
  /** When, on this computer's clock, the status last changed. Used to say plainly when nothing has. */
  changedAt: number;
  /** A replay: the seconds into the run being shown, instead of the time since it started. */
  clock?: number;
  /** A replay: every event of the run up to the moment shown (the status keeps only the latest 60). */
  history?: Activity[];
  /** Counts the times the server's answer differed from the finished draft first shown from what the page kept: a
   * screen that made its own copy of the first view (the report) starts again from the new one. */
  revision?: number;
}

export function finished(view: RunView): boolean {
  const state = view.status.state;
  if (state === "failed") return true;
  return (state === "ready" || state === "finalized") && view.draft !== null;
}

/** The full view is fetched again only when something the document shows has moved on. */
export function needsFullView(before: RunStatus, after: RunStatus): boolean {
  if (before.state !== after.state) return true;
  return (after.sections_ready?.length ?? 0) > (before.sections_ready?.length ?? 0);
}

// A run just started from this page: what is known before the server first answers, so the document
// shows the request at once instead of a blank wait.
const started = new Map<string, RunStatus>();

export function rememberStarted(runId: string, request: string, model: string | null, made?: { mode: string | null; models: string[] }): void {
  const now = new Date().toISOString();
  started.set(runId, {
    run_id: runId,
    request: request.trim(),
    state: "queued",
    model,
    ...(made ? { mode: made.mode, models: made.models } : {}),
    procedure_kind: null,
    researchers: [],
    notices: [],
    error: null,
    citations_checked: 0,
    citations_verified: 0,
    started: now,
    updated: now,
  });
}

/** Follows a run: the status about once a second, the full view when a section is ready or the state
 * changes, until the run is ready or failed. Components read the parts they need from the store. A finished draft
 * the page has kept (lib/reads) is shown at once and asked for again; a draft being written is never kept. */
export function useLiveRun(runId: string, pollMs = POLL_MS): { store: Store<LiveRun>; replace: (view: RunView) => void } {
  const client = useClient();
  const store = useMemo(() => {
    const seed = started.get(runId);
    const kept = seed ? null : keptRun(client, runId);
    return createStore<LiveRun>({ view: seed ? { status: seed, draft: null } : kept, error: null, changedAt: Date.now(), revision: 0 });
  }, [client, runId]);

  useEffect(() => {
    let live = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let failures = 0;
    let lastStatus = "";
    let answered = false;
    // What was shown from the page's own copy, to tell whether the server's answer differs from it.
    const shown = store.get().view;
    let kept = shown && keptRun(client, runId) === shown ? JSON.stringify(shown) : null;

    async function ask() {
      try {
        const before = answered ? store.get().view : null;
        let view: RunView;
        if (!before) {
          view = await client.getRun(runId);
        } else {
          const answer = await client.getRunStatus(runId);
          if (answer.draft) view = answer; // a server that does not know ?part=status answers in full
          else if (needsFullView(before.status, answer.status) || (finishedState(answer.status) && !before.draft)) {
            view = await client.getRun(runId);
          } else view = { status: answer.status, draft: before.draft };
        }
        if (!live) return;
        answered = true;
        failures = 0;
        keepRun(client, view);
        const status = JSON.stringify(view.status);
        const current = store.get();
        if (kept !== null) {
          // The first answer after the kept copy: nothing changes on screen when it says the same.
          const same = JSON.stringify(view) === kept;
          kept = null;
          lastStatus = status;
          if (same) {
            if (!finished(view)) timer = setTimeout(ask, pollMs);
            return;
          }
          store.set({ view, error: null, changedAt: Date.now(), revision: (current.revision ?? 0) + 1 });
        } else if (status !== lastStatus || view.draft !== current.view?.draft) {
          lastStatus = status;
          store.set({ ...current, view, error: null, changedAt: Date.now() });
        }
        if (!finished(view)) timer = setTimeout(ask, pollMs);
      } catch (e) {
        if (!live || e instanceof KeyRejected) return;
        if (e instanceof ApiError && e.status === 404) {
          store.set({ ...store.get(), error: e.message });
          return;
        }
        failures += 1;
        timer = setTimeout(ask, Math.min(pollMs * 2 ** failures, MAX_WAIT_MS));
      }
    }
    ask();
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [client, runId, pollMs, store]);

  const replace = useCallback(
    (view: RunView) => {
      keepRun(client, view);
      store.set({ ...store.get(), view });
    },
    [client, store],
  );
  return { store, replace };
}

function finishedState(status: RunStatus): boolean {
  return status.state === "ready" || status.state === "finalized";
}
