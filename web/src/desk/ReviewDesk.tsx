// Reviewing a finished draft: read it, see each quote lit in its source, decide the open items one at a
// time, edit in place, finalize, download Word. The draft's data rules (saving, the server's re-check,
// the copies kept in this browser) are the same as before; only the surface changed.
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useClient } from "../api/context";
import type { Block as BlockData, Citation, Draft, Lesson, RunView, SourceStatus, Suggestion } from "../api/types";
import { shortDate, statusQualifier } from "../api/messages";
import { useModeNames } from "../lib/modes";
import { BarActions, BarMid } from "../components/BarSlots";
import { Frame } from "../components/Frame";
import { Icon } from "../components/Icon";
import { pendingDraft, useDraftSave, type SaveState } from "../hooks/useDraftSave";
import type { LiveRun } from "../hooks/useLiveRun";
import { useCommands } from "../lib/commands";
import { allBlocks, chipLabel, citedRefs, needsAttention, openFlags, openFlagsBySection } from "../lib/draft";
import { pendingLessons } from "../lib/lessons";
import { keptLibrary, sharedLibrary } from "../lib/models";
import { afterFinalize } from "../lib/reads";
import { loadTimeline } from "../lib/timelines";
import { loadSection, useSections } from "../lib/sections";
import { forgetRun, keepDraft, keptDraft, originalKey } from "../lib/storage";
import { useStore, type Store } from "../lib/store";
import { TEMPLATE } from "../lib/template";
import { toast } from "../lib/toast";
import { href, navigate } from "../lib/router";
import { NOTE_HEADING, type BlockActions } from "./Block";
import { flash, jumpToSection, Outline, revealBlock, useCurrentSection } from "./Outline";
import { LightNav, NoCitations, placeNames, usesOf, type LightView } from "./RunDesk";
import { Sections, type FlagActions, type SheetState } from "./Sheet";
import { downloadWord, WordButton } from "./WordButton";
import { Decide, itemOrder } from "./light/Decide";
import { AssistPanel, type AssistState } from "./light/Assist";
import { CitedList } from "./light/CitedList";
import { FinalizedView, FinalizeView } from "./light/Finalize";
import { liveRows } from "./light/Live";
import { PracticeView } from "./light/Practice";
import { SourceView, StepView } from "./light/SourceView";
import { Strips, type StripRow } from "./light/Strips";
import { Summary } from "./light/Summary";

/** The draft as TraceBright delivered it, kept in this browser (until finalized, at most seven days)
 * so edits can be compared with it. */
function rememberOriginal(draft: Draft, finalized: boolean): Draft {
  if (finalized) return draft;
  const saved = keptDraft(originalKey(draft.run_id));
  if (saved) return saved;
  keepDraft(originalKey(draft.run_id), draft);
  return draft;
}

const SAVE_WORDS: Record<SaveState, string> = {
  saved: "Saved",
  pending: "Saving…",
  saving: "Saving…",
  retrying: "Not saved, trying again",
};

const mapBlocks = (d: Draft, fn: (b: BlockData) => BlockData): Draft => ({
  ...d,
  sections: d.sections.map((s) => {
    const blocks = s.blocks.map(fn);
    return blocks.every((b, i) => b === s.blocks[i]) ? s : { ...s, blocks };
  }),
});

const typing = (t: EventTarget | null) => {
  const el = t as HTMLElement | null;
  return !!el && (el.tagName === "TEXTAREA" || el.tagName === "INPUT" || el.tagName === "SELECT" || el.isContentEditable);
};

interface Props {
  store: Store<LiveRun>;
  runId: string;
  onReplace: (view: RunView) => void;
  /** The draft has just become ready while the page watched. */
  arriving?: boolean;
}

export function ReviewDesk({ store, runId, onReplace, arriving: arrivingNow = false }: Props) {
  useModeNames();
  const [arriving] = useState(arrivingNow);
  const client = useClient();
  const view = useStore(store, (s) => s.view!, Object.is);
  const status = view.status;
  const [finalizedAt, setFinalizedAt] = useState<string | null>(() =>
    view.draft!.state === "finalized" || status.state === "finalized" ? status.updated : null,
  );
  const finalized = finalizedAt !== null;
  const [draft, setDraft] = useState<Draft>(() => (finalized ? null : pendingDraft(runId)) ?? view.draft!);
  const [startDirty] = useState(() => !finalized && pendingDraft(runId) !== null);
  const original = useMemo(() => rememberOriginal(view.draft!, finalized), [view.draft, finalized]);
  const [filter, setFilter] = useState<"all" | "review">("all");
  const [light, setLight] = useState<LightView>({ kind: "home" });
  const [from, setFrom] = useState<LightView | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [learned, setLearned] = useState<number | null>(null);
  const [learnNotice, setLearnNotice] = useState<string | null>(null);
  const [lessons, setLessons] = useState<Lesson[] | null>(null);
  const [skipped, setSkipped] = useState<ReadonlySet<string>>(new Set());
  const wrap = useRef<HTMLElement | null>(null);
  const lightBox = useRef<HTMLElement | null>(null);
  const returnFocus = useRef<HTMLElement | null>(null);

  const save = useDraftSave(runId, draft, setDraft, !finalized, startDirty);
  const refs = useMemo(() => citedRefs(draft), [draft]);
  const sections = useSections(refs, runId);
  const finalizedOn = finalizedAt ? shortDate(finalizedAt) : null;
  const where = useMemo(() => placeNames(draft), [draft]);
  const uses = useMemo(() => usesOf(draft, where), [draft, where]);
  const here = useCurrentSection(wrap);

  // Each source's status, from the run's own record where it has one, else from the sections as they load.
  const sourceStatus = useMemo(() => {
    const m = new Map<string, SourceStatus>();
    for (const s of status.sources ?? []) m.set(s.source_id, s.status);
    return m;
  }, [status.sources]);
  const statuses = new Map<string, { status: SourceStatus } | null>();
  for (const ref of refs) {
    const s = sections.get(ref);
    if (s) statuses.set(ref, s);
    else if (sourceStatus.has(ref.split("#")[0])) statuses.set(ref, { status: sourceStatus.get(ref.split("#")[0])! });
    else if (s === null) statuses.set(ref, null);
  }
  const statusKnown = refs.every((r) => statuses.has(r));
  const qualifierKey = refs
    .map((ref) => {
      const s = sections.get(ref);
      const q = s ? statusQualifier(s.status, s.origin, s.retrieved, s.status_note) : sourceStatus.has(ref.split("#")[0]) ? statusQualifier(sourceStatus.get(ref.split("#")[0])!, "library", "", "") : "";
      return `${ref}\u0001${q}`;
    })
    .join("\u0002");
  const qualifiers = useMemo(() => {
    const m = new Map<string, string>();
    for (const pair of qualifierKey.split("\u0002")) {
      const [ref, q] = pair.split("\u0001");
      if (q) m.set(ref, q);
    }
    return m;
  }, [qualifierKey]);

  // Lessons are loaded when the draft uses one (for its date) or when a practice part is opened.
  const needLessons = draft.lessons_applied.length > 0 || light.kind === "practice";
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
  const lessonDates = useMemo(() => {
    const m = new Map<string, string | null>();
    for (const b of allBlocks(draft)) {
      if (b.basis !== "practice_lesson") continue;
      const l = lessons?.find((x) => (b.lesson_id ? x.lesson_id === b.lesson_id : x.block_id === b.block_id));
      m.set(b.block_id, l?.date ?? b.lesson_date ?? null);
    }
    return m;
  }, [draft, lessons]);

  const originalText = useMemo(() => new Map(allBlocks(original).map((b) => [b.block_id, b.text])), [original]);

  // Latest values for the stable actions below.
  const latest = useRef({ draft, original, originalText, light, finalized, filter });
  latest.current = { draft, original, originalText, light, finalized, filter };

  const show = useCallback((next: LightView, keepFrom = false) => {
    if (!keepFrom) setFrom(null);
    setLight(next);
    lightBox.current?.scrollTo?.({ top: 0 });
  }, []);

  const home = useCallback(() => {
    setFrom(null);
    setLight({ kind: "home" });
    const back = returnFocus.current;
    returnFocus.current = null;
    if (back?.isConnected) back.focus({ preventScroll: true });
  }, []);

  const update = useCallback((change: (d: Draft) => Draft) => setDraft((d) => change(d)), []);

  const ensureVisible = useCallback((blockId: string) => {
    if (latest.current.filter === "review" && !document.getElementById(`block-${blockId}`)) setFilter("all");
  }, []);

  const goTo = useCallback(
    (blockId: string, focus = true) => {
      ensureVisible(blockId);
      requestAnimationFrame(() => {
        const el = revealBlock(wrap.current, blockId);
        if (focus) el?.focus({ preventScroll: true });
        flash(el);
      });
    },
    [ensureVisible],
  );

  const decide = useCallback(
    (flagId: string | null) => {
      const d = latest.current.draft;
      const order = itemOrder(d);
      const target = flagId ?? order.find((f) => !f.resolved)?.flag_id ?? null;
      setFrom(null);
      setEditing(null);
      setLight({ kind: "decide", flagId: target });
      const flag = order.find((f) => f.flag_id === target);
      if (flag?.block_id) {
        const id = flag.block_id;
        ensureVisible(id);
        requestAnimationFrame(() => revealBlock(wrap.current, id));
      } else if (flag) {
        requestAnimationFrame(() => {
          const el = document.getElementById(`flag-${flag.flag_id}`);
          el?.scrollIntoView?.({ block: "center" });
          flash(el);
        });
      }
    },
    [ensureVisible],
  );

  const actions = useMemo<BlockActions>(
    () => ({
      select(blockId, index) {
        const block = allBlocks(latest.current.draft).find((b) => b.block_id === blockId);
        if (!block) return;
        returnFocus.current = null;
        const first = block.citations.findIndex((c) => c.check !== "verified");
        show({ kind: "step", blockId, index: index ?? (first >= 0 ? first : 0) });
      },
      openCitation(blockId, index) {
        const l = latest.current.light;
        if (l.kind === "step" && l.blockId === blockId && l.index === index) return home();
        returnFocus.current = document.activeElement as HTMLElement;
        show({ kind: "step", blockId, index });
      },
      peekCitation: (c) => void loadSection(client, c.section_ref, runId),
      openPractice(blockId) {
        returnFocus.current = document.activeElement as HTMLElement;
        show({ kind: "practice", blockId });
      },
      openFlag: (flagId) => decide(flagId),
      edit(blockId) {
        if (latest.current.finalized) return;
        ensureVisible(blockId);
        setEditing(blockId);
        requestAnimationFrame(() => revealBlock(wrap.current, blockId, false));
      },
      changeText(blockId, text) {
        const before = latest.current.originalText;
        update((d) => mapBlocks(d, (b) => (b.block_id === blockId ? { ...b, text, edited_by_staff: before.has(blockId) ? before.get(blockId) !== text : true } : b)));
      },
      finishText(blockId, text) {
        setEditing((e) => (e === blockId ? null : e));
        if (!text.trim() && !latest.current.originalText.has(blockId)) actions.remove(blockId);
        else requestAnimationFrame(() => document.getElementById(`block-${blockId}`)?.focus({ preventScroll: true }));
      },
      addAfter(blockId, what) {
        const id = `${blockId.split(".")[0]}.staff-${Date.now().toString(36)}`;
        update((d) => ({
          ...d,
          sections: d.sections.map((s) => {
            const at = s.blocks.findIndex((b) => b.block_id === blockId);
            if (at < 0) return s;
            const near = s.blocks[at];
            const step = near.kind === "step" || s.number === 7;
            const fresh: BlockData =
              what === "note"
                ? { block_id: id, kind: "paragraph", heading: NOTE_HEADING, actor: null, text: "", citations: [], basis: "none_identified", edited_by_staff: true }
                : { block_id: id, kind: step ? "step" : near.kind, heading: null, actor: near.actor ?? (step ? "Staff" : null), text: "", citations: [], basis: "none_identified", edited_by_staff: true };
            const blocks = [...s.blocks];
            blocks.splice(at + 1, 0, fresh);
            return { ...s, blocks };
          }),
        }));
        setEditing(id);
      },
      restore(blockId) {
        const before = allBlocks(latest.current.original).find((b) => b.block_id === blockId);
        if (!before) return;
        update((d) => mapBlocks(d, (b) => (b.block_id === blockId ? { ...before } : b)));
        toast("TraceBright’s words are back");
      },
      remove(blockId) {
        update((d) => ({
          ...d,
          sections: d.sections.map((s) => ({ ...s, blocks: s.blocks.filter((b) => b.block_id !== blockId) })),
          flags: d.flags.map((f) => (f.block_id === blockId ? { ...f, block_id: null } : f)),
        }));
        const l = latest.current.light;
        if ((l.kind === "step" || l.kind === "practice") && l.blockId === blockId) home();
      },
    }),
    [client, runId, show, home, decide, update, ensureVisible],
  );

  const resolve = useCallback(
    (flagId: string, note: string | null) => {
      const order = itemOrder(latest.current.draft);
      const at = order.findIndex((f) => f.flag_id === flagId);
      const next = [...order.slice(at + 1), ...order.slice(0, at)].find((f) => !f.resolved && f.flag_id !== flagId);
      update((d) => ({ ...d, flags: d.flags.map((f) => (f.flag_id === flagId ? { ...f, resolved: true, resolution_note: note } : f)) }));
      const left = order.filter((f) => !f.resolved && f.flag_id !== flagId).length;
      toast(left ? `Resolved. ${left} open.` : "Every item has a decision.");
      if (latest.current.light.kind === "decide") {
        if (next) decide(next.flag_id);
        else setLight({ kind: "decide", flagId: null });
      }
    },
    [update, decide],
  );
  const reopen = useCallback(
    (flagId: string) => update((d) => ({ ...d, flags: d.flags.map((f) => (f.flag_id === flagId ? { ...f, resolved: false, resolution_note: null } : f)) })),
    [update],
  );
  const skip = useCallback(
    (flagId: string) => {
      setSkipped((s) => new Set(s).add(flagId));
      const order = itemOrder(latest.current.draft);
      const at = order.findIndex((f) => f.flag_id === flagId);
      const next = [...order.slice(at + 1), ...order.slice(0, at)].find((f) => !f.resolved);
      if (next) decide(next.flag_id);
    },
    [decide],
  );

  const flagActions = useMemo<FlagActions>(() => ({ decide, goTo, reopen }), [decide, goTo, reopen]);

  // Help on open items. Looking for a source runs on the server for 10 to 20 seconds; its answer is kept
  // per part, so moving about the draft does not lose it.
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
  /** Whether a part's words and citations are still TraceBright's, so the edited mark follows the truth. */
  const stillOriginal = useCallback((b: BlockData) => {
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
          b.block_id === blockId
            ? { ...b, edited_by_staff: true, citations: b.citations.map((c, i) => (i === index ? { ...c, quote: words, check: "not_verified", reason: null } : c)) }
            : b,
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
  const assistFor = (blockId: string) => {
    const block = allBlocks(draft).find((b) => b.block_id === blockId);
    if (!block || finalized) return null;
    const added = new Set(block.citations.map((c) => `${c.section_ref}\u0000${c.quote}`));
    return (
      <AssistPanel
        state={assists.get(blockId)}
        runId={runId}
        added={added}
        onLook={() => lookForSource(blockId)}
        onAdd={(s) => addSuggestion(blockId, s)}
        onOpen={(s) => {
          setFrom(light);
          setLight({ kind: "section", ref: s.citation.section_ref });
        }}
      />
    );
  };
  /** Look for a source is offered on a part with no authority, and on one whose open item says a named law is not cited. */
  const offersAssist = (b: BlockData) =>
    !finalized &&
    !(b.heading === NOTE_HEADING && b.kind === "paragraph") &&
    ((b.basis === "none_identified" && !/^(1|12)\./.test(b.block_id)) || draft.flags.some((f) => !f.resolved && f.block_id === b.block_id && f.type === "missing_reference"));

  async function finalize() {
    await save.flush();
    const result = await client.finalize(runId, draft);
    forgetRun(runId);
    setLearned(result.lessons.length);
    setLearnNotice(result.notice ?? null);
    setDraft(result.draft);
    setFinalizedAt(result.finalized);
    setEditing(null);
    setLight({ kind: "home" });
    toast("Finalized");
    onReplace({ status: { ...status, state: "finalized", updated: result.finalized }, draft: result.draft });
    afterFinalize(client, runId, result.finalized);
  }

  // Keys: J and K move between parts, [ and ] between a part's sources, E edits, O opens the items,
  // Escape goes back. Deciding has its own keys (R, E, J, K) in its card.
  const visibleBlocks = useMemo(() => allBlocks(draft).filter((b) => filter === "all" || needsAttention(draft, b)), [draft, filter]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.defaultPrevented || e.metaKey || e.ctrlKey || e.altKey || typing(e.target)) return;
      if ((e.target as HTMLElement).closest?.(".menu, [role='menu']")) return;
      const l = latest.current.light;
      if (e.key === "Escape") {
        if (l.kind !== "home") {
          e.preventDefault();
          if (from) {
            setLight(from);
            setFrom(null);
          } else home();
        }
        return;
      }
      if (l.kind === "decide" || l.kind === "finalize") return;
      const key = e.key.toLowerCase();
      if (key === "j" || key === "k") {
        e.preventDefault();
        const current = l.kind === "step" || l.kind === "practice" ? l.blockId : null;
        const at = visibleBlocks.findIndex((b) => b.block_id === current);
        const next = visibleBlocks[at < 0 ? (key === "j" ? 0 : visibleBlocks.length - 1) : Math.min(visibleBlocks.length - 1, Math.max(0, at + (key === "j" ? 1 : -1)))];
        if (!next) return;
        actions.select(next.block_id);
        const el = revealBlock(wrap.current, next.block_id);
        el?.focus({ preventScroll: true });
      } else if ((e.key === "]" || e.key === "[") && l.kind === "step") {
        const block = allBlocks(latest.current.draft).find((b) => b.block_id === l.blockId);
        if (!block || block.citations.length < 2) return;
        e.preventDefault();
        const n = block.citations.length;
        setLight({ ...l, index: (l.index + (e.key === "]" ? 1 : -1) + n) % n });
      } else if (key === "e" && (l.kind === "step" || l.kind === "practice") && !latest.current.finalized) {
        e.preventDefault();
        actions.edit(l.blockId);
      } else if (key === "o" && !latest.current.finalized && openFlags(latest.current.draft).length) {
        e.preventDefault();
        decide(null);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [actions, decide, home, from, visibleBlocks]);

  // Hovering a part on the sheet picks out its sources on the map.
  useEffect(() => {
    const el = wrap.current;
    if (!el || light.kind !== "home") return;
    let last = "";
    const over = (e: MouseEvent) => {
      const blk = (e.target as HTMLElement).closest?.(".blk") as HTMLElement | null;
      const id = blk?.dataset.block ?? "";
      if (id === last) return;
      last = id;
      const picked = new Set(id ? (allBlocks(latest.current.draft).find((b) => b.block_id === id)?.citations.filter((c) => c.check === "verified").map((c) => c.section_ref) ?? []) : []);
      for (const cell of document.querySelectorAll<HTMLElement>(".light .cell[data-ref]")) cell.classList.toggle("is-pick", picked.has(cell.dataset.ref!));
    };
    el.addEventListener("mouseover", over);
    return () => el.removeEventListener("mouseover", over);
  }, [light.kind]);

  useEffect(() => {
    document.title = `${draft.title} · TraceBright`;
  }, [draft.title]);

  const open = openFlags(draft);
  const openBySection = useMemo(() => openFlagsBySection(draft), [draft]);
  const toCheck = visibleBlocks.length && filter === "review" ? visibleBlocks.length : allBlocks(draft).filter((b) => needsAttention(draft, b)).length;
  const allReady = useMemo(() => TEMPLATE.map((_, i) => i + 1), []);
  const titles = useMemo(() => new Map(draft.sections.map((s) => [s.number, s.title])), [draft.sections]);

  const lightView = light;
  const selected =
    lightView.kind === "step"
      ? { blockId: lightView.blockId, index: lightView.index }
      : lightView.kind === "practice"
        ? { blockId: lightView.blockId, index: -1 }
        : null;
  const traced = lightView.kind === "decide" && lightView.flagId ? (draft.flags.find((f) => f.flag_id === lightView.flagId)?.block_id ?? null) : null;
  const sheetState = useMemo<SheetState>(
    () => ({ selected, traced, editing, filter }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [selected?.blockId, selected?.index, traced, editing, filter],
  );

  // The map of where the quotes come from: the run's own strips, or for runs saved before reading progress
  // was kept, the cited sections alone.
  const quotesBySource = useMemo(() => {
    const m = new Map<string, Set<string>>();
    for (const b of allBlocks(draft)) for (const c of b.citations) if (c.check === "verified") {
      const id = c.section_ref.split("#")[0];
      m.set(id, (m.get(id) ?? new Set()).add(`${c.section_ref}\u0000${c.quote}`));
    }
    return m;
  }, [draft]);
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

  // Runs saved before reading progress was kept name their sources from the library list.
  const derived = !status.sources?.length;
  const [libraryTitles, setLibraryTitles] = useState<Map<string, string> | null>(() => {
    const kept = keptLibrary(client);
    return kept ? new Map(kept.sources.map((s) => [s.source_id, s.title])) : null;
  });
  useEffect(() => {
    if (!derived) return;
    let live = true;
    sharedLibrary(client)
      .then((l) => live && setLibraryTitles(new Map(l.sources.map((s) => [s.source_id, s.title]))))
      .catch(() => {});
    return () => {
      live = false;
    };
  }, [client, derived]);
  const mapRows: StripRow[] = useMemo(() => {
    if (status.sources?.length) {
      return liveRows(status).map((r) => ({ ...r, counts: { read: r.read.size, quotes: quotesBySource.get(r.id)?.size ?? 0 } }));
    }
    const bySource = new Map<string, string[]>();
    for (const ref of refs) {
      const id = ref.split("#")[0];
      bySource.set(id, [...(bySource.get(id) ?? []), ref]);
    }
    return Array.from(bySource.entries()).map(([id, list]) => {
      const first = sections.get(list[0]);
      const found = new Map<number, string | undefined>();
      list.forEach((ref, i) => found.set(i, ref));
      return {
        id,
        title: libraryTitles?.get(id) ?? (first ? first.citation.replace(/\s*(§|CRM-|Rule|\d+\.\d+).*$/, "").replace(/,\s*$/, "") || id : id),
        status: (first?.status ?? sourceStatus.get(id) ?? "unknown") as SourceStatus,
        count: list.length,
        read: new Set<number>(),
        found,
        counts: { cited: list.length, quotes: quotesBySource.get(id)?.size ?? 0 },
      };
    });
  }, [status, refs, sections, sourceStatus, quotesBySource, libraryTitles]);
  const labelOf = (ref: string) => {
    const u = uses(ref)[0];
    const s = sections.get(ref);
    return s ? `${s.citation}, ${s.heading}` : u ? chipLabel(u.citation) : ref;
  };

  const firstMiss = allBlocks(draft).find((b) => b.citations.some((c) => c.check !== "verified"));

  useCommands("review", () => {
    const list = [];
    if (!finalized && open.length) list.push({ group: "This draft", label: `Decide the ${open.length} open items`, keys: "O", run: () => decide(null) });
    list.push({ group: "This draft", label: "Download Word", run: () => void downloadWord(client, runId, draft.title).catch((e) => toast((e as Error).message)) });
    if (!finalized) list.push({ group: "This draft", label: "Finalize…", run: () => show({ kind: "finalize" }) });
    list.push(
      filter === "all"
        ? { group: "This draft", label: "Show only the parts to check", run: () => setFilter("review") }
        : { group: "This draft", label: "Show all parts", run: () => setFilter("all") },
    );
    list.push({ group: "This draft", label: "Before you rely on it (the summary)", run: home });
    if (canReplay) list.push({ group: "This draft", label: "Replay how it was made", run: () => navigate({ page: "replay", runId }) });
    for (const s of draft.sections) list.push({ group: "Go to section", label: `${s.number}  ${s.title}`, run: () => jumpToSection(wrap.current, s.number) });
    list.push({ group: "Move", label: "Next part", keys: "J", run: () => window.dispatchEvent(new KeyboardEvent("keydown", { key: "j" })) });
    list.push({ group: "Move", label: "Previous part", keys: "K", run: () => window.dispatchEvent(new KeyboardEvent("keydown", { key: "k" })) });
    return list;
  });

  // The light table.
  let body: ReactNode;
  const back = from ? (from.kind === "decide" ? "Back to the item" : from.kind === "source" ? "Back to the source" : "Back") : "Back to the summary";
  const goBack = () => {
    if (from) {
      setLight(from);
      setFrom(null);
    } else home();
  };
  if (lightView.kind === "step") {
    const block = allBlocks(draft).find((b) => b.block_id === lightView.blockId);
    if (block) {
      const label = where(block.block_id) ?? "This part";
      const cites = block.citations;
      body = (
        <>
          <LightNav
            label={back}
            onBack={goBack}
            right={
              cites.length > 1 ? (
                <span className="keys-inline" aria-hidden="true">
                  <kbd>[</kbd>
                  <kbd>]</kbd> source <kbd>J</kbd>
                  <kbd>K</kbd> part
                </span>
              ) : (
                <span className="keys-inline" aria-hidden="true">
                  <kbd>J</kbd>
                  <kbd>K</kbd> part
                </span>
              )
            }
          />
          <h2 className="visually-hidden">{label}</h2>
          <StepView
            block={block}
            label={label}
            index={lightView.index}
            runId={runId}
            uses={uses}
            qualifiers={qualifiers}
            onPick={(index) => setLight({ kind: "step", blockId: block.block_id, index })}
            onGoTo={(id) => goTo(id)}
            onUseWords={finalized ? undefined : (index, words) => takeSourceWords(block.block_id, index, words)}
            replacedNote={(index) =>
              replaced.has(`${block.block_id}#${index}`) && !finalized ? (
                <p className="use-words">
                  <span className="muted">You replaced the quote with the source’s words.</span>
                  <button type="button" className="link-btn" onClick={() => undoWords(block.block_id, index)}>
                    Put the earlier quote back
                  </button>
                </p>
              ) : null
            }
            extra={cites.length > 0 && offersAssist(block) ? <div className="panel assist-box">{assistFor(block.block_id)}</div> : null}
            empty={
              block.basis === "practice_lesson" ? (
                <PracticeView lessons={lessons} where={label} />
              ) : (
                <NoCitations block={block} where={label}>
                  {offersAssist(block) ? assistFor(block.block_id) : null}
                </NoCitations>
              )
            }
          />
        </>
      );
    }
  } else if (lightView.kind === "source") {
    const row = mapRows.find((r) => r.id === lightView.sourceId);
    const list = refs.filter((r) => r.split("#")[0] === lightView.sourceId).sort((a, b) => a.localeCompare(b, "en", { numeric: true }));
    body = (
      <>
        <LightNav label={back} onBack={goBack} />
        <CitedList
          title={row?.title ?? lightView.sourceId}
          status={row?.status ?? "unknown"}
          refs={list}
          runId={runId}
          usesOf={uses}
          onOpen={(ref) => {
            setFrom(lightView);
            setLight({ kind: "section", ref });
          }}
        />
      </>
    );
  } else if (lightView.kind === "section") {
    const n = uses(lightView.ref).length;
    body = (
      <>
        <LightNav label={back} onBack={goBack} right={`${n} ${n === 1 ? "quote" : "quotes"} from this section`} />
        <SourceView sectionRef={lightView.ref} runId={runId} uses={uses(lightView.ref)} focus={null} onGoTo={(id) => goTo(id)} />
      </>
    );
  } else if (lightView.kind === "practice") {
    body = (
      <>
        <LightNav label={back} onBack={goBack} />
        <PracticeView lessons={lessons} where={where(lightView.blockId) ?? "This part"} />
      </>
    );
  } else if (lightView.kind === "decide" && !finalized) {
    body = (
      <Decide
        draft={draft}
        runId={runId}
        flagId={lightView.flagId}
        skipped={skipped}
        where={where}
        onMove={(id) => decide(id)}
        onResolve={resolve}
        onReopen={reopen}
        onSkip={skip}
        onEdit={(id) => actions.edit(id)}
        onOpenSource={(blockId, index) => {
          setFrom(lightView);
          setLight({ kind: "step", blockId, index });
        }}
        onShowStep={(id) => goTo(id, false)}
        onFinalize={() => show({ kind: "finalize" })}
        onClose={home}
        onUseWords={takeSourceWords}
        assist={(blockId) => assistFor(blockId)}
      />
    );
  } else if (lightView.kind === "finalize" && !finalized) {
    body = <FinalizeView draft={draft} lessons={pendingLessons(original, draft)} onCancel={home} onConfirm={finalize} />;
  } else if (finalized) {
    body = (
      <>
        <FinalizedView draft={draft} runId={runId} finalizedOn={finalizedOn!} learned={learned} notice={learnNotice} />
        {mapRows.length > 0 && (
          <>
            <h3 className="sub-lt">
              Where the quotes come from<span>Select a lit section to open it</span>
            </h3>
            <Strips rows={mapRows} label="Where the quotes come from" onOpen={(ref) => show({ kind: "section", ref })} onOpenSource={(sourceId) => show({ kind: "source", sourceId })} labelOf={labelOf} keyFor={status.sources?.length ? "live" : "cited"} fold={8} />
          </>
        )}
        <Summary
          draft={draft}
          status={status}
          statuses={statuses}
          statusKnown={statusKnown}
          finalized
          mapRows={[]}
          mapKey="live"
          onOpenMiss={null}
          onDecide={() => decide(null)}
          onFinalize={() => {}}
          onOpenRef={(ref) => show({ kind: "section", ref })}
          labelOf={labelOf}
          replayHref={canReplay ? href({ page: "replay", runId }) : null}
          runId={runId}
        />
      </>
    );
  } else {
    body = (
      <Summary
        draft={draft}
        status={status}
        statuses={statuses}
        statusKnown={statusKnown}
        finalized={false}
        mapRows={mapRows}
        mapKey={status.sources?.length ? "live" : "cited"}
        onOpenMiss={
          firstMiss
            ? () => {
                const i = firstMiss.citations.findIndex((c) => c.check !== "verified");
                show({ kind: "step", blockId: firstMiss.block_id, index: i });
                requestAnimationFrame(() => revealBlock(wrap.current, firstMiss.block_id));
              }
            : null
        }
        onDecide={() => decide(null)}
        onFinalize={() => show({ kind: "finalize" })}
        onOpenRef={(ref) => show({ kind: "section", ref })}
        onOpenSource={(sourceId) => show({ kind: "source", sourceId })}
        labelOf={labelOf}
        replayHref={canReplay ? href({ page: "replay", runId }) : null}
        runId={runId}
        arriving={arriving}
      />
    );
  }

  const deciding = lightView.kind === "decide";
  return (
    <>
      <BarMid>
        {finalized ? (
          <span className="state is-final">
            <Icon name="check" />
            Finalized by staff, {finalizedOn}
          </span>
        ) : (
          <>
            <span className="stamp-badge">Advisory draft</span>
            <span className={`saved save-${save.state}`} role="status">
              {save.state === "retrying" && <Icon name="warning" />}
              {save.state === "saved" && <Icon name="check" />}
              {SAVE_WORDS[save.state]}
            </span>
          </>
        )}
      </BarMid>
      <BarActions>
        {finalized ? (
          <WordButton runId={runId} title={draft.title} primary />
        ) : (
          <>
            {open.length > 0 && (
              <button type="button" className={`btn${deciding ? "" : " btn-primary"}`} onClick={() => decide(null)}>
                Decide items <span className="count num">{open.length}</span>
              </button>
            )}
            <WordButton runId={runId} title={draft.title} />
            <button
              type="button"
              className={`btn${open.length === 0 ? " btn-primary" : ""}`}
              aria-describedby="finalize-what"
              onClick={() => show({ kind: "finalize" })}
            >
              Finalize…
            </button>
            <span id="finalize-what" className="visually-hidden">
              Records that staff reviewed this draft and stops editing.
            </span>
          </>
        )}
      </BarActions>
      <Frame
        mode="review"
        scrollKey={runId}
        sheetRef={wrap}
        lightRef={lightBox}
        railLabel="Sections"
        rail={
          <Outline
            ready={allReady}
            open={openBySection}
            here={here}
            titles={titles}
            onJump={(n) => jumpToSection(wrap.current, n)}
            filter={{ value: filter, toCheck, onChange: setFilter }}
          />
        }
        sheet={
          <div className="sheet">
            <header className="sheet-head">
              <p className={`stamp${finalized ? " is-final" : ""}`}>
                <b>{finalized ? "Finalized" : "Advisory draft"}</b>
                <span>{finalized ? `By staff on ${finalizedOn}` : "Not final until staff finalize it"}</span>
              </p>
              <p className="epigraph">“{status.request}”</p>
              <h1 className="doc-title">{draft.title}</h1>
              <p className="doc-meta">Drafted {shortDate(status.started)}.</p>
              {filter === "review" && (
                <p className="filter-note" role="status">
                  Showing only the {toCheck === 1 ? "1 part" : `${toCheck} parts`} to check, and section 12.{" "}
                  <button type="button" className="link-btn" onClick={() => setFilter("all")}>
                    Show everything
                  </button>
                </p>
              )}
            </header>
            <Sections
              draft={draft}
              ready={allReady}
              live={false}
              readOnly={finalized}
              finalized={finalized}
              state={sheetState}
              qualifiers={qualifiers}
              lessonDates={lessonDates}
              rechecked={save.rechecked}
              originalText={originalText}
              actions={actions}
              flagActions={flagActions}
            />
          </div>
        }
        lightLabel="Light table"
        light={body}
      />
    </>
  );
}
