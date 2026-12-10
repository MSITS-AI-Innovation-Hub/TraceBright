import { useCallback, useEffect, useRef, useState, type Dispatch, type SetStateAction } from "react";
import { KeyRejected } from "../api/client";
import { useClient } from "../api/context";
import type { Draft } from "../api/types";
import { applyCheck } from "../lib/draft";
import { afterSave } from "../lib/reads";
import { keepDraft, keptDraft, pendingKey } from "../lib/storage";

export type SaveState = "saved" | "pending" | "saving" | "retrying";

export const SAVE_DELAY_MS = 1000;
export const RETRY_MS = 5000;

export { pendingKey };

export function pendingDraft(runId: string): Draft | null {
  return keptDraft(pendingKey(runId));
}

/** Saves the draft one second after the last change. A failed save keeps the edit in the
 * browser and tries again until it goes through. When the server answers with the draft as it
 * checked it, its citation marks replace the page's own for every part whose words still match. */
export function useDraftSave(
  runId: string,
  draft: Draft,
  setDraft: Dispatch<SetStateAction<Draft>>,
  enabled: boolean,
  startDirty = false,
) {
  const client = useClient();
  const [state, setState] = useState<SaveState>(startDirty ? "pending" : "saved");
  // The words of each part as the server last checked them. A draft that came from the server was
  // checked there, edits included; a copy kept in this browser after a failed save was not.
  const [rechecked, setRechecked] = useState<Map<string, string>>(() =>
    startDirty ? new Map() : new Map(draft.sections.flatMap((s) => s.blocks.map((b) => [b.block_id, b.text] as [string, string]))),
  );
  const latest = useRef(draft);
  const version = useRef(0);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const initial = useRef<Draft | null>(startDirty ? null : draft);
  const fromServer = useRef<Draft | null>(null);

  const save = useCallback(async () => {
    const sending = version.current;
    setState("saving");
    try {
      const sent = latest.current;
      const answer = await client.saveDraft(runId, sent);
      const checked = answer && typeof answer === "object" ? answer.draft : undefined;
      // What the draft now is, as the server checked it, for the next time it is opened and the lists.
      afterSave(client, runId, checked && Array.isArray(checked.sections) ? checked : sent);
      if (checked && Array.isArray(checked.sections)) {
        setRechecked(new Map(checked.sections.flatMap((s) => s.blocks.map((b) => [b.block_id, b.text] as [string, string]))));
        setDraft((d) => {
          const merged = applyCheck(d, checked);
          if (merged !== d) fromServer.current = merged;
          return merged;
        });
      }
      if (version.current === sending) {
        localStorage.removeItem(pendingKey(runId));
        setState("saved");
      }
    } catch (e) {
      if (e instanceof KeyRejected) return;
      if (version.current === sending) {
        setState("retrying");
        timer.current = setTimeout(save, RETRY_MS);
      }
    }
  }, [client, runId, setDraft]);

  useEffect(() => {
    latest.current = draft;
    if (draft === initial.current) return;
    if (draft === fromServer.current) {
      if (version.current > 0 && localStorage.getItem(pendingKey(runId))) keepDraft(pendingKey(runId), draft);
      return;
    }
    if (!enabled) return;
    version.current += 1;
    keepDraft(pendingKey(runId), draft);
    setState((s) => (s === "retrying" ? s : "pending"));
    clearTimeout(timer.current);
    timer.current = setTimeout(save, SAVE_DELAY_MS);
  }, [draft, enabled, runId, save]);

  useEffect(() => () => clearTimeout(timer.current), []);

  const flush = useCallback(async () => {
    if (state === "saved") return;
    clearTimeout(timer.current);
    await save();
  }, [save, state]);

  return { state, flush, rechecked };
}
