// The modes a draft can be made in (as the server names them) and the one setting staff can change today:
// whether drafts use the newer models or the models on the agency's AWS account. Both are kept by the page's cache
// (lib/cache) and shown at once; the models setting is asked again whenever Settings opens.
import { useEffect } from "react";
import type { Client } from "../api/client";
import type { ModeId, Modes, OlderModeId, RunMode, RunStatus, Settings, StartRunInput } from "../api/types";
import { cacheOf, useCached, type Cached } from "./cache";
import { afterSettings, keys } from "./reads";
import { createStore, useStore } from "./store";

/** The modes in force now. Asked again after the models setting changes, since it changes them. */
export function sharedModes(client: Client): Promise<Modes> {
  return cacheOf(client)
    .load(keys.modes, () => client.getModes(), { whenStale: true })
    .then((m) => {
      known.set(m.modes);
      return m;
    });
}

/** The modes for a screen: what is kept at once, asked again when out of date. */
export function useModes(client: Client): Cached<Modes> {
  const modes = useCached(client, keys.modes, () => client.getModes());
  useEffect(() => {
    if (modes.data) known.set(modes.data.modes);
  }, [modes.data]);
  return modes;
}

/** The modes last heard of, to name a mode by its id anywhere on the page. */
const known = createStore<RunMode[]>([]);

// Drafts made before the two modes, and this computer's memory, may keep an older id.
const OLDER: Record<OlderModeId, ModeId> = { quality: "expert", balanced: "professional", low_cost: "professional" };

/** A mode's id as the server names modes now: "quality" is "expert"; "balanced" and "low_cost" are "professional". */
export function currentModeId(id: string | null | undefined): string | null {
  if (!id) return null;
  return OLDER[id as OlderModeId] ?? id;
}

/** A mode's name as the server gives it; until it has answered, the id in words ("expert" is "Expert"). */
export function modeName(id: string | null | undefined): string | null {
  const now = currentModeId(id);
  if (!now) return null;
  const given = known.get().find((m) => m.id === now)?.name;
  if (given) return given;
  const words = now.replace(/_/g, " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/** Draws again once the server's mode names arrive, for a screen that names a mode. */
export function useModeNames(): void {
  useStore(known, (m) => m.length, Object.is);
}

const LAST = "tracebright.mode";

/** The mode chosen last on this computer, in today's ids; the board's one-click start uses it too. */
export function lastMode(): string | null {
  return currentModeId(localStorage.getItem(LAST));
}

export function rememberMode(id: ModeId): void {
  localStorage.setItem(LAST, id);
}

/** The mode to start in: the last one chosen if it is still offered, else the server's default. */
export function startingMode(modes: RunMode[]): RunMode | null {
  const last = lastMode();
  return modes.find((m) => m.id === last) ?? modes.find((m) => m.default) ?? modes[0] ?? null;
}

/** "7¢" under one dollar, "$1.50" from one dollar; null when not known. */
export function costShort(usd: number | null | undefined): string | null {
  if (typeof usd !== "number" || !Number.isFinite(usd) || usd < 0) return null;
  const cents = Math.round(usd * 100);
  if (cents >= 100) return `$${(cents / 100).toFixed(2)}`;
  return cents < 1 && usd > 0 ? "<1¢" : `${cents}¢`;
}

// The models setting, as the server last said it: `on` is the newer models; off, the agency's AWS models.
export interface OutsideState {
  known: boolean;
  allowed: boolean;
  on: boolean;
}

export const outside = createStore<OutsideState>({ known: false, allowed: false, on: false });

export function useOutside(): OutsideState {
  return useStore(outside, (s) => s, Object.is);
}

const stateOf = (answer: Settings): OutsideState => ({
  known: true,
  allowed: Boolean(answer.outside_models?.allowed),
  on: Boolean(answer.outside_models?.on),
});

/** The setting as last heard, at once, if it is kept (before the server has been asked this time). */
export function keptSettings(client: Client): void {
  const kept = cacheOf(client).value<Settings>(keys.settings);
  if (kept && !outside.get().known) outside.set(stateOf(kept));
}

/** As the server says it now. `whenStale`: an answer of the last few seconds will do. */
export async function loadSettings(client: Client, { whenStale = false } = {}): Promise<void> {
  try {
    const answer = await cacheOf(client).load(keys.settings, () => client.getSettings(), { whenStale });
    outside.set(stateOf(answer));
  } catch {
    // A server without settings has nothing to set: the page carries on as before.
    if (!outside.get().known) outside.set({ known: true, allowed: false, on: false });
  }
}

/** Uses the newer models (true) or the agency's AWS models (false). Throws the server's plain-word refusal. */
export async function setOutside(client: Client, on: boolean): Promise<void> {
  const answer = await client.setOutsideModels(on);
  cacheOf(client).put(keys.settings, answer);
  outside.set(stateOf(answer));
  // The modes in force and the models offered change with it.
  afterSettings(client);
}

/** Trying a draft again: the same request in the same mode (by today's ids), on the models in force now. */
export function againInput(status: Pick<RunStatus, "request" | "mode" | "usage">): StartRunInput {
  const mode = currentModeId(status.mode ?? status.usage?.mode ?? null);
  return mode === "professional" || mode === "expert" ? { request: status.request, mode } : { request: status.request };
}
