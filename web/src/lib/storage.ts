// Copies of drafts kept in this browser. Drafts can hold MDRS text, so each copy is kept only as long as
// it is needed: unsaved edits until they are saved, the delivered draft until the procedure is finalized,
// and never longer than seven days. Signing out (a rejected key) clears them all.
import type { Draft } from "../api/types";

export const KEEP_DAYS = 7;
const KEEP_MS = KEEP_DAYS * 86_400_000;
const PREFIXES = ["tracebright.pending.", "tracebright.original."];

export const pendingKey = (runId: string) => `tracebright.pending.${runId}`;
export const originalKey = (runId: string) => `tracebright.original.${runId}`;

interface Kept {
  at: number;
  draft: Draft;
}

export function keepDraft(key: string, draft: Draft, now = Date.now()): void {
  localStorage.setItem(key, JSON.stringify({ at: now, draft } satisfies Kept));
}

export function keptDraft(key: string, now = Date.now()): Draft | null {
  const raw = localStorage.getItem(key);
  if (!raw) return null;
  try {
    const kept = JSON.parse(raw) as Partial<Kept>;
    if (typeof kept.at === "number" && kept.draft && now - kept.at < KEEP_MS) return kept.draft;
  } catch {
    // An unreadable copy is no use to anyone.
  }
  localStorage.removeItem(key);
  return null;
}

export function forgetRun(runId: string): void {
  localStorage.removeItem(pendingKey(runId));
  localStorage.removeItem(originalKey(runId));
}

function draftKeys(): string[] {
  const keys: string[] = [];
  for (let i = 0; i < localStorage.length; i++) {
    const key = localStorage.key(i);
    if (key && PREFIXES.some((p) => key.startsWith(p))) keys.push(key);
  }
  return keys;
}

/** Removes every copy older than seven days, or in an older format without a date. */
export function sweepDrafts(now = Date.now()): void {
  for (const key of draftKeys()) keptDraft(key, now);
}

export function forgetAllDrafts(): void {
  for (const key of draftKeys()) localStorage.removeItem(key);
}
