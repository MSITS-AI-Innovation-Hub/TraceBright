// Section text, kept by the page's cache (lib/cache) for this tab: fetched once and shown at once after that.
// Hovering a citation or selecting a step fetches ahead, so the source opens at once. A section that is not there,
// or could not be fetched, is remembered as missing for a few seconds only, so it is asked again soon.
import { useEffect, useState } from "react";
import type { Client } from "../api/client";
import { useClient } from "../api/context";
import type { Section } from "../api/types";
import { cacheOf } from "./cache";
import { keys } from "./reads";

const MISSING_MS = 15_000;
const missing = new WeakMap<Client, Map<string, number>>();

function missingOf(client: Client): Map<string, number> {
  let found = missing.get(client);
  if (!found) missing.set(client, (found = new Map()));
  return found;
}

export function loadSection(client: Client, ref: string, runId?: string): Promise<Section | null> {
  const key = keys.section(ref, runId);
  const cache = cacheOf(client);
  const kept = cache.value<Section>(key);
  if (kept !== undefined && cache.isFresh(key)) return Promise.resolve(kept);
  const gone = missingOf(client).get(key);
  if (gone !== undefined && Date.now() - gone < MISSING_MS) return Promise.resolve(null);
  const asked = cache.load(key, () => client.getSection(ref, runId)).then(
    (section) => section,
    () => {
      // Not there, or not reachable: said so for a few seconds, then asked again.
      if (kept === undefined) missingOf(client).set(key, Date.now());
      return kept ?? null;
    },
  );
  // Kept words are given at once while they are asked for again.
  return kept !== undefined ? Promise.resolve(kept) : asked;
}

/** The section if it has arrived: undefined while it is on its way (or not asked for yet), null when it is not there. */
export function knownSection(client: Client, ref: string, runId?: string): Section | null | undefined {
  const key = keys.section(ref, runId);
  const kept = cacheOf(client).value<Section>(key);
  if (kept !== undefined) return kept;
  const gone = missingOf(client).get(key);
  return gone !== undefined && Date.now() - gone < MISSING_MS ? null : undefined;
}

export function useSection(ref: string | null, runId?: string): Section | null | undefined {
  const client = useClient();
  const [, setTick] = useState(0);
  const value = ref ? knownSection(client, ref, runId) : undefined;
  useEffect(() => {
    if (!ref || knownSection(client, ref, runId) !== undefined) return;
    let live = true;
    loadSection(client, ref, runId).then(() => live && setTick((t) => t + 1));
    return () => {
      live = false;
    };
  }, [client, ref, runId]);
  return value;
}

/** Several sections at once, for counts over a whole draft. The map grows as they arrive. */
export function useSections(refs: string[], runId?: string): Map<string, Section | null> {
  const client = useClient();
  const key = refs.join("|");
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let live = true;
    let waiting = 0;
    for (const ref of refs) {
      if (knownSection(client, ref, runId) !== undefined) continue;
      waiting += 1;
      loadSection(client, ref, runId).then(() => {
        waiting -= 1;
        if (live && waiting === 0) setTick((t) => t + 1);
      });
    }
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [client, key, runId]);
  const found = new Map<string, Section | null>();
  for (const ref of refs) {
    const value = knownSection(client, ref, runId);
    if (value !== undefined) found.set(ref, value);
  }
  void tick;
  return found;
}
