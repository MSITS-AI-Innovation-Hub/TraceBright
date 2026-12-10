// The models answering now and the library list, kept by the page's cache (lib/cache): the access-key check asks for
// the models, the start of a session brings them, and every screen that needs either uses that same answer.
import type { Client } from "../api/client";
import { rememberModelLabels } from "../api/messages";
import type { Library, ModelChoice } from "../api/types";
import { cacheOf } from "./cache";
import { keys } from "./reads";

export function sharedModels(client: Client): Promise<ModelChoice[]> {
  return cacheOf(client)
    .load(keys.models, () => client.getModels(), { whenStale: true })
    .then((models) => {
      rememberModelLabels(models);
      return models;
    });
}

/** Keep an answer already in hand (from the access-key check). */
export function keepModels(client: Client, models: ModelChoice[]): void {
  rememberModelLabels(models);
  cacheOf(client).put(keys.models, models);
}

/** Ask again, after a setting changes which models are offered. */
export function forgetModels(client: Client): void {
  cacheOf(client).invalidate(keys.models);
}

/** The library list: the ask screen, the run screen, older drafts' maps, Methodology and the Library share it. */
export function sharedLibrary(client: Client): Promise<Library> {
  return cacheOf(client).load(keys.library, () => client.getLibrary(), { whenStale: true });
}

/** The library list if it is kept, at once; else null. */
export function keptLibrary(client: Client): Library | null {
  return cacheOf(client).value<Library>(keys.library) ?? null;
}
