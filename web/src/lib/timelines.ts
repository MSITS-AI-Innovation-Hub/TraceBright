// A finished run's timeline, kept by the page's cache (lib/cache) for the life of the page: it never changes, so a
// replay needs no network once it starts. A run with no timeline is remembered as having none.
import type { Client } from "../api/client";
import { ApiError } from "../api/client";
import type { Timeline } from "../api/types";
import { cacheOf } from "./cache";
import { keys } from "./reads";

const none = new WeakMap<Client, Set<string>>();

export function loadTimeline(client: Client, runId: string): Promise<Timeline | null> {
  let missing = none.get(client);
  if (!missing) none.set(client, (missing = new Set()));
  if (missing.has(runId)) return Promise.resolve(null);
  return cacheOf(client)
    .load(keys.timeline(runId), () => client.getTimeline(runId), { whenStale: true })
    .catch((error) => {
      if (error instanceof ApiError && error.status === 404) missing!.add(runId);
      return null;
    });
}
