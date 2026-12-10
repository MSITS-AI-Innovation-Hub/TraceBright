// The drafts made lately, for the side menu's Recents and the home page's cards: one list for both, the run list the
// page's cache keeps (lib/cache). It is shown at once from what is kept, brought by the start of a session, asked
// again on a change of screen when it is more than a few seconds old, and changed by the page itself when it starts,
// archives or finalizes a draft.
import { useCallback, useMemo, useSyncExternalStore } from "react";
import type { Client } from "../api/client";
import type { RunSummary } from "../api/types";
import { cacheOf } from "./cache";
import { keys } from "./reads";

export interface Recent {
  /** Newest first, without the archived ones; null until the first answer. */
  runs: RunSummary[] | null;
  failed: boolean;
}

/** Ask the server again if the list is not fresh; a second call while one is on its way waits for that one. */
export function refreshRecent(client: Client): Promise<void> {
  return cacheOf(client)
    .load(keys.runs(), () => client.listRuns(), { whenStale: true })
    .then(
      () => {},
      () => {},
    );
}

export function useRecent(client: Client): Recent {
  const cache = cacheOf(client);
  const key = keys.runs();
  const subscribe = useCallback((fn: () => void) => cache.subscribe(key, fn), [cache, key]);
  const version = useCallback(() => cache.version(key), [cache, key]);
  useSyncExternalStore(subscribe, version, version);
  const rows = cache.value<RunSummary[]>(key) ?? null;
  const failed = Boolean(cache.failure(key)) && rows === null;
  const runs = useMemo(() => (rows ? [...rows].sort((a, b) => b.started.localeCompare(a.started)) : null), [rows]);
  return { runs, failed };
}

/** A draft's name in a list: its title once it has one, else the request as typed. */
export const draftName = (run: Pick<RunSummary, "title" | "request">) => run.title?.trim() || run.request.trim();
