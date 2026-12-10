// The rules a reviewed draft follows, whatever shows it: the draft as staff change it, saved a second after each
// change with the server's re-check laid over it, the copy TraceBright delivered (to compare and to put back), the
// sources' statuses, lessons, help looking for a source, deciding, finalizing. The same rules as the classic report.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useClient } from "../../api/context";
import type { Block, Citation, Draft, Lesson, RunView, SourceStatus, Suggestion } from "../../api/types";
import { shortDate, statusQualifier } from "../../api/messages";
import { pendingDraft, useDraftSave } from "../../hooks/useDraftSave";
import type { LiveRun } from "../../hooks/useLiveRun";
import { allBlocks, citedRefs } from "../../lib/draft";
import { useSections } from "../../lib/sections";
import { forgetRun, keepDraft, keptDraft, originalKey } from "../../lib/storage";
import { useStore, type Store } from "../../lib/store";
import { afterFinalize } from "../../lib/reads";
import { loadTimeline } from "../../lib/timelines";
import { toast } from "../../lib/toast";
import { NOTE_HEADING } from "../Block";
import type { AssistState } from "../light/Assist";


/** The draft as TraceBright delivered it, kept in this browser until finalized, so edits can be compared with it. */
function rememberOriginal(draft: Draft, finalized: boolean): Draft {
  if (finalized) return draft;
  const saved = keptDraft(originalKey(draft.run_id));
  if (saved) return saved;
  keepDraft(originalKey(draft.run_id), draft);
  return draft;
}

export const mapBlocks = (d: Draft, fn: (b: Block) => Block): Draft => ({
  ...d,
  sections: d.sections.map((s) => {
    const blocks = s.blocks.map(fn);
    return blocks.every((b, i) => b === s.blocks[i]) ? s : { ...s, blocks };
  }),
});

export const isNote = (b: Pick<Block, "kind" | "heading">) => b.kind === "paragraph" && b.heading === NOTE_HEADING;

export function useReviewDraft(store: Store<LiveRun>, runId: string, onReplace: (view: RunView) => void) {
  const client = useClient();
  const view = useStore(store, (s) => s.view!, Object.is);
  const status = view.status;
  const [finalizedAt, setFinalizedAt] = useState<string | null>(() => (view.draft!.state === "finalized" || status.state === "finalized" ? status.updated : null));
  const finalized = finalizedAt !== null;
  const [draft, setDraft] = useState<Draft>(() => (finalized ? null : pendingDraft(runId)) ?? view.draft!);
  const [startDirty] = useState(() => !finalized && pendingDraft(runId) !== null);
  const original = useMemo(() => rememberOriginal(view.draft!, finalized), [view.draft, finalized]);
  const originalText = useMemo(() => new Map(allBlocks(original).map((b) => [b.block_id, b.text])), [original]);
  const save = useDraftSave(runId, draft, setDraft, !finalized, startDirty);
  const refs = useMemo(() => citedRefs(draft), [draft]);
  const sections = useSections(refs, runId);

  // Each source's status, from the run's own record where it has one, else from the sections as they load.
  const runStatuses = useMemo(() => {
    const m = new Map<string, SourceStatus>();
    for (const s of status.sources ?? []) m.set(s.source_id, s.status);
    return m;
  }, [status.sources]);
  const statusOf = useCallback(
    (ref: string): SourceStatus | null => sections.get(ref)?.status ?? runStatuses.get(ref.split("#")[0]) ?? null,
    [sections, runStatuses],
  );
  const statusKey = refs.map((r) => `${r}\u0001${statusOf(r) ?? ""}\u0001${sections.get(r) ? statusQualifier(sections.get(r)!.status, sections.get(r)!.origin, sections.get(r)!.retrieved, sections.get(r)!.status_note) : ""}`).join("\u0002");
  /** The status in a few words after a citation, when its source is not in force: "2013 edition", "synthetic". */
  const qualifiers = useMemo(() => {
    const m = new Map<string, string>();
    for (const row of statusKey.split("\u0002")) {
      const [ref, st, q] = row.split("\u0001");
      const words = q || (st ? statusQualifier(st as SourceStatus, "library", "", "") : "");
      if (words) m.set(ref, words);
    }
    return m;
  }, [statusKey]);
  const statusesKnown = refs.every((r) => statusOf(r) !== null || sections.get(r) === null);

  // Lessons: loaded when the draft uses one (for its date) or a practice part is opened.
  const [lessons, setLessons] = useState<Lesson[] | null>(null);
  const [wantLessons, setWantLessons] = useState(false);
  const needLessons = draft.lessons_applied.length > 0 || wantLessons;
  useEffect(() => {
    if (!needLessons || lessons !== null) return;
    let live = true;
    client
      .getLessons()
      .then((all) => live && setLessons(all.filter((l) => draft.lessons_applied.includes(l.lesson_id))))
      .catch(() => live && setLessons([]));
    return () => {
      live = false;
    };
  }, [client, needLessons, lessons, draft.lessons_applied]);
  const lessonFor = useCallback(
    (b: Block) => lessons?.find((x) => (b.lesson_id ? x.lesson_id === b.lesson_id : x.block_id === b.block_id)) ?? null,
    [lessons],
  );
  const lessonDate = useCallback((b: Block) => lessonFor(b)?.date ?? b.lesson_date ?? null, [lessonFor]);

  const latest = useRef({ draft, original, originalText });
  latest.current = { draft, original, originalText };
  const update = useCallback((change: (d: Draft) => Draft) => setDraft((d) => change(d)), []);

  // Words and parts.
  const changeText = useCallback(
    (blockId: string, text: string) => {
      const before = latest.current.originalText;
      update((d) => mapBlocks(d, (b) => (b.block_id === blockId ? { ...b, text, edited_by_staff: before.has(blockId) ? before.get(blockId) !== text : true } : b)));
    },
    [update],
  );
  const restore = useCallback(
    (blockId: string) => {
      const before = allBlocks(latest.current.original).find((b) => b.block_id === blockId);
      if (!before) return;
      update((d) => mapBlocks(d, (b) => (b.block_id === blockId ? { ...before } : b)));
      toast("TraceBright’s words are back");
    },
    [update],
  );
  /** A new step or note after a part; returns its id, to edit at once. */
  const addAfter = useCallback(
    (blockId: string, what: "step" | "note") => {
      const id = `${blockId.split(".")[0]}.staff-${Date.now().toString(36)}`;
      update((d) => ({
        ...d,
        sections: d.sections.map((s) => {
          const at = s.blocks.findIndex((b) => b.block_id === blockId);
          if (at < 0) return s;
          const near = s.blocks[at];
          const step = near.kind === "step" || s.number === 7;
          const fresh: Block =
            what === "note"
              ? { block_id: id, kind: "paragraph", heading: NOTE_HEADING, actor: null, text: "", citations: [], basis: "none_identified", edited_by_staff: true }
              : { block_id: id, kind: step ? "step" : near.kind, heading: null, actor: near.actor ?? (step ? "Staff" : null), text: "", citations: [], basis: "none_identified", edited_by_staff: true };
          const blocks = [...s.blocks];
          blocks.splice(at + 1, 0, fresh);
          return { ...s, blocks };
        }),
      }));
      return id;
    },
    [update],
  );
  const remove = useCallback(
    (blockId: string) =>
      update((d) => ({
        ...d,
        sections: d.sections.map((s) => ({ ...s, blocks: s.blocks.filter((b) => b.block_id !== blockId) })),
        flags: d.flags.map((f) => (f.block_id === blockId ? { ...f, block_id: null } : f)),
      })),
    [update],
  );

  // Deciding.
  const resolve = useCallback(
    (flagId: string, note: string | null) => {
      const left = latest.current.draft.flags.filter((f) => !f.resolved && f.flag_id !== flagId).length;
      update((d) => ({ ...d, flags: d.flags.map((f) => (f.flag_id === flagId ? { ...f, resolved: true, resolution_note: note } : f)) }));
      toast(left ? `Resolved. ${left} open.` : "Every item has a decision.");
    },
    [update],
  );
  const reopen = useCallback(
    (flagId: string) => update((d) => ({ ...d, flags: d.flags.map((f) => (f.flag_id === flagId ? { ...f, resolved: false, resolution_note: null } : f)) })),
    [update],
  );

  // Help on open items. Looking for a source runs on the server for 10 to 20 seconds; its answer is kept per part.
  const [assists, setAssists] = useState<ReadonlyMap<string, AssistState>>(new Map());
  const [replaced, setReplaced] = useState<ReadonlyMap<string, Citation>>(new Map());
  const lookForSource = useCallback(
    (blockId: string) => {
      setAssists((m) => new Map(m).set(blockId, { phase: "looking", since: Date.now() }));
      client
        .findSource(runId, blockId)
        .then((answer) => setAssists((m) => new Map(m).set(blockId, { phase: "done", answer })))
        .catch((e: Error) => setAssists((m) => new Map(m).set(blockId, { phase: "error", message: e.message })));
    },
    [client, runId],
  );
  const stillOriginal = useCallback((b: Block) => {
    const before = allBlocks(latest.current.original).find((x) => x.block_id === b.block_id);
    return Boolean(before && before.text === b.text && JSON.stringify(before.citations) === JSON.stringify(b.citations));
  }, []);
  const addSuggestion = useCallback(
    (blockId: string, s: Suggestion) => {
      // Never shown as found until the server's check on save says so.
      const added: Citation = { ...s.citation, check: "not_verified", reason: null };
      update((d) => mapBlocks(d, (b) => (b.block_id === blockId ? { ...b, citations: [...b.citations, added], basis: "cited", edited_by_staff: true } : b)));
      toast("Added. The quote is checked when the draft saves.");
    },
    [update],
  );
  const takeSourceWords = useCallback(
    (blockId: string, index: number, words: string) => {
      const block = allBlocks(latest.current.draft).find((b) => b.block_id === blockId);
      if (!block) return;
      setReplaced((m) => new Map(m).set(`${blockId}#${index}`, block.citations[index]));
      update((d) =>
        mapBlocks(d, (b) =>
          b.block_id === blockId ? { ...b, edited_by_staff: true, citations: b.citations.map((c, i) => (i === index ? { ...c, quote: words, check: "not_verified", reason: null } : c)) } : b,
        ),
      );
      toast("Quote replaced. It is checked when the draft saves.");
    },
    [update],
  );
  const undoWords = useCallback(
    (blockId: string, index: number) => {
      const before = replaced.get(`${blockId}#${index}`);
      if (!before) return;
      setReplaced((m) => {
        const next = new Map(m);
        next.delete(`${blockId}#${index}`);
        return next;
      });
      update((d) =>
        mapBlocks(d, (b) => {
          if (b.block_id !== blockId) return b;
          const back = { ...b, citations: b.citations.map((c, i) => (i === index ? before : c)) };
          return { ...back, edited_by_staff: !stillOriginal(back) };
        }),
      );
      toast("The earlier quote is back.");
    },
    [replaced, update, stillOriginal],
  );
  /** Look for a source is offered on a part with no authority, and on one whose open item says a named law is not cited. */
  const offersAssist = useCallback(
    (b: Block) =>
      !finalized &&
      !isNote(b) &&
      ((b.basis === "none_identified" && !/^(1|12)\./.test(b.block_id)) || latest.current.draft.flags.some((f) => !f.resolved && f.block_id === b.block_id && f.type === "missing_reference")),
    [finalized],
  );

  // Finalizing.
  const [learned, setLearned] = useState<number | null>(null);
  const [learnNotice, setLearnNotice] = useState<string | null>(null);
  const finalize = useCallback(async () => {
    await save.flush();
    const result = await client.finalize(runId, latest.current.draft);
    forgetRun(runId);
    setLearned(result.lessons.length);
    setLearnNotice(result.notice ?? null);
    setDraft(result.draft);
    setFinalizedAt(result.finalized);
    toast("Finalized");
    onReplace({ status: { ...status, state: "finalized", updated: result.finalized }, draft: result.draft });
    afterFinalize(client, runId, result.finalized);
  }, [client, runId, save, status, onReplace]);

  // A run made since timelines were saved can be played back; older runs are not offered a replay.
  const [canReplay, setCanReplay] = useState(false);
  const hasLive = Boolean(status.activity?.length);
  useEffect(() => {
    if (!hasLive) return;
    let live = true;
    loadTimeline(client, runId).then((t) => live && setCanReplay(Boolean(t?.snapshots.length)));
    return () => {
      live = false;
    };
  }, [client, runId, hasLive]);

  return {
    status,
    draft,
    original,
    originalText,
    finalized,
    finalizedOn: finalizedAt ? shortDate(finalizedAt) : null,
    save,
    refs,
    sections,
    statusOf,
    statusesKnown,
    qualifiers,
    lessons,
    wantLessons: () => setWantLessons(true),
    lessonFor,
    lessonDate,
    changeText,
    restore,
    addAfter,
    remove,
    resolve,
    reopen,
    assists,
    replaced,
    lookForSource,
    addSuggestion,
    takeSourceWords,
    undoWords,
    offersAssist,
    finalize,
    learned,
    learnNotice,
    canReplay,
  };
}

export type ReviewDraft = ReturnType<typeof useReviewDraft>;
