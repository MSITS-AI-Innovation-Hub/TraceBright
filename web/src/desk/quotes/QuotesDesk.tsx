// The report, quotes beside: the procedure on the left, each part's quoted words beside it with the law's name, read
// across with no click. One number for each quoted passage. Choosing one opens its source over the quotes column with
// the words lit; nothing on the page moves. A status is a filled tag, an action is a bordered button, and a part's
// buttons show only while it is in focus. The rules of the draft (saving, the re-check, deciding, finalizing) are the
// classic report's (useReviewDraft).
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useClient } from "../../api/context";
import type { Block, Flag, RunView, SourceStatus } from "../../api/types";
import { daggerWords, flagWords, shortDate } from "../../api/messages";
import { BarActions, BarMid } from "../../components/BarSlots";
import { Icon } from "../../components/Icon";
import type { LiveRun } from "../../hooks/useLiveRun";
import { useCommands } from "../../lib/commands";
import { allBlocks, chipLabel, openFlagsBySection, places, stepNumbers } from "../../lib/draft";
import { pendingLessons } from "../../lib/lessons";
import { useModeNames } from "../../lib/modes";
import { keptLibrary, sharedLibrary } from "../../lib/models";
import { citationKey, passages, type Passage } from "../../lib/passages";
import { href, navigate } from "../../lib/router";
import type { Store } from "../../lib/store";
import { toast } from "../../lib/toast";
import { prefersReduced } from "../Outline";
import { downloadWord, WordButton } from "../WordButton";
import { AssistPanel } from "../light/Assist";
import { itemOrder, citationFor, ITEM_NAMES } from "../light/Decide";
import { FinalizedView, FinalizeView } from "../light/Finalize";
import { Story } from "../light/Story";
import { FLAG_ICONS } from "../Sheet";
import { Chip, citeState, KeyChip, StatusTag, Tag } from "./marks";
import { BasisPage, CitePage, FlagPage, SectionPage } from "./Pages";
import { Part, type PartActions } from "./Part";
import { Rail } from "./Rail";
import { isNote, useReviewDraft, type ReviewDraft } from "./useReviewDraft";

type Open =
  | { kind: "cite"; blockId: string; index: number }
  | { kind: "flag"; flagId: string }
  | { kind: "basis"; blockId: string; what: "practice" | "edited" | "none" }
  | { kind: "section"; ref: string; quote: string | null; back: Open | null }
  | { kind: "finalize" }
  | { kind: "finalized" };

const SAVE_WORDS = { saved: "Saved", pending: "Saving…", saving: "Saving…", retrying: "Not saved, trying again" } as const;

const typing = (t: EventTarget | null) => {
  const el = t as HTMLElement | null;
  return !!el && (el.tagName === "TEXTAREA" || el.tagName === "INPUT" || el.tagName === "SELECT" || el.isContentEditable);
};

const KEY_ROWS: [string[], string][] = [
  [["J", "K"], "Next, previous part"],
  [["Enter"], "Open the part’s source"],
  [["[", "]"], "Previous, next citation of the part"],
  [["N", "P"], "Next, previous open item"],
  [["R"], "Mark the open item resolved"],
  [["E"], "Edit the part"],
  [["Esc"], "Close, or stop editing"],
  [["?"], "This list"],
];

/** The section whose heading was passed last while scrolling. */
function useHere(box: React.RefObject<HTMLElement | null>): number | null {
  const [here, setHere] = useState<number | null>(1);
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    let frame = 0;
    const look = () => {
      frame = 0;
      const line = el.getBoundingClientRect().top + 110;
      let found: number | null = null;
      for (const h of el.querySelectorAll<HTMLElement>("[data-sec]")) if (h.getBoundingClientRect().top <= line) found = Number(h.dataset.sec);
      setHere(found ?? 1);
    };
    const onScroll = () => {
      if (!frame) frame = requestAnimationFrame(look);
    };
    look();
    el.addEventListener("scroll", onScroll, { passive: true });
    return () => {
      el.removeEventListener("scroll", onScroll);
      cancelAnimationFrame(frame);
    };
  }, [box]);
  return here;
}

/** Scroll `box` so `el` sits a little below its top, unless it is already well in view. */
function reveal(box: HTMLElement | null, el: HTMLElement | null, force = false) {
  if (!box || !el) return;
  const b = box.getBoundingClientRect();
  const r = el.getBoundingClientRect();
  if (!force && r.top >= b.top + 24 && r.bottom <= b.bottom - 40) return;
  const top = box.scrollTop + r.top - b.top - Math.min(b.height * 0.26, 170);
  box.scrollTo({ top: Math.max(0, top), behavior: prefersReduced() ? "auto" : "smooth" });
}

function Facts({ r, list }: { r: ReviewDraft; list: Passage[] }) {
  const { draft } = r;
  const state = (p: Passage) => {
    const all = p.uses.map((u) => draft.sections.flatMap((s) => s.blocks).find((b) => b.block_id === u.blockId)?.citations[u.index]).filter(Boolean);
    if (all.every((c) => c!.check === "verified")) return "found";
    return all.some((c) => citeState(c!) === "review") ? "review" : "pending";
  };
  const states = list.map(state);
  const found = states.filter((s) => s === "found").length;
  const review = states.filter((s) => s === "review").length;
  // Not confirmed in force: not marked in force, or found on the web (the Word file's head note counts the same).
  const unconfirmed = list.filter((p, i) => states[i] === "found" && r.qualifiers.has(p.sectionRef)).length;
  const parts = allBlocks(draft).filter((b) => !isNote(b));
  const expected = new Set(draft.sections.filter((s) => s.number !== 1).flatMap((s) => s.blocks.map((b) => b.block_id)));
  const none = parts.filter((b) => b.basis === "none_identified" && expected.has(b.block_id)).length;
  const practice = parts.filter((b) => b.basis === "practice_lesson").length;
  const edited = parts.filter((b) => b.edited_by_staff).length;
  const open = draft.flags.filter((f) => !f.resolved).length;
  const cell = (n: number | string, label: ReactNode) => (
    <div className="fc">
      <dt>{label}</dt>
      <dd className="num">{n}</dd>
    </div>
  );
  return (
    <div className="qb-facts" role="group" aria-label="Before you rely on it">
      <div>
        <p className="fg-h">
          Quoted passages <b className="num">{list.length}</b>
        </p>
        <dl className="fg-row">
          {cell(found, <><KeyChip state="found" />Found</>)}
          {cell(review, <><KeyChip state="review" />Needs review</>)}
          {cell(r.statusesKnown ? unconfirmed : "…", <><Icon name="old_edition" />Unconfirmed source</>)}
        </dl>
      </div>
      <div>
        <p className="fg-h">
          Parts <b className="num">{parts.length}</b>
        </p>
        <dl className="fg-row">
          {cell(none, <><Icon name="none" />No authority</>)}
          {cell(practice, <><span className="k-practice"><Icon name="practice" /></span>MDRS practice</>)}
          {cell(edited, <><span className="k-edited"><Icon name="edited" /></span>Edited</>)}
        </dl>
      </div>
      <div>
        <p className="fg-h">
          Open items <b className="num">{draft.flags.length}</b>
        </p>
        <dl className="fg-row">
          {cell(open, <><Icon name="flag" />To decide</>)}
          {cell(draft.flags.length - open, <><Icon name="check" />Resolved</>)}
        </dl>
      </div>
    </div>
  );
}

interface Props {
  store: Store<LiveRun>;
  runId: string;
  onReplace: (view: RunView) => void;
  arriving?: boolean;
}

export function QuotesDesk({ store, runId, onReplace }: Props) {
  useModeNames();
  const client = useClient();
  const r = useReviewDraft(store, runId, onReplace);
  const { draft, status, finalized } = r;
  const [cur, setCur] = useState<string | null>(null);
  const [open, setOpen] = useState<Open | null>(null);
  const [tab, setTab] = useState<"sections" | "todo">("sections");
  const [editing, setEditing] = useState<string | null>(null);
  const [keys, setKeys] = useState(false);
  const stage = useRef<HTMLDivElement>(null);
  const main = useRef<HTMLDivElement>(null);
  const page = useRef<HTMLElement>(null);
  const trigger = useRef<HTMLElement | null>(null);
  const editFrom = useRef<string>("");
  const here = useHere(stage);

  const where = useMemo(() => places(draft), [draft]);
  const whereOf = useCallback((id: string | null) => (id ? (where.get(id) ?? "This part") : "Whole draft"), [where]);
  const numbers = useMemo(() => stepNumbers(draft), [draft]);
  const list = useMemo(() => passages(draft), [draft]);
  const byKey = useMemo(() => new Map(list.map((p) => [p.key, p])), [list]);
  const numsOf = useMemo(() => {
    const m = new Map<string, number[]>();
    for (const b of allBlocks(draft)) m.set(b.block_id, b.citations.map((c) => byKey.get(citationKey(c))?.n ?? 0));
    return m;
  }, [draft, byKey]);
  // The sections whose source is an older edition, proposed or repealed, with why their citations carry the dagger.
  // Keyed by its words, so the parts keep the same map while the statuses that matter stay the same.
  const daggerKey = r.refs.map((ref) => `${ref}\u0001${daggerWords(r.statusOf(ref))}`).join("\u0002");
  const daggers = useMemo(() => {
    const m = new Map<string, string>();
    for (const row of daggerKey.split("\u0002")) {
      const [ref, words] = row.split("\u0001");
      if (words) m.set(ref, words);
    }
    return m;
  }, [daggerKey]);
  const order = useMemo(() => itemOrder(draft), [draft]);
  const openBySection = useMemo(() => openFlagsBySection(draft), [draft]);
  const flagsByBlock = useMemo(() => {
    const m = new Map<string, Flag[]>();
    for (const f of draft.flags) if (f.block_id) m.set(f.block_id, [...(m.get(f.block_id) ?? []), f]);
    return m;
  }, [draft.flags]);
  const blocks = useMemo(() => allBlocks(draft), [draft]);
  const blockOf = useCallback((id: string) => blocks.find((b) => b.block_id === id), [blocks]);

  const latest = useRef({ draft, open, cur, editing, order, finalized, blocks });
  latest.current = { draft, open, cur, editing, order, finalized, blocks };
  // The draft's rules change identity on every change; the parts' actions read them here so they stay the same.
  const rules = useRef(r);
  rules.current = r;
  const keysOpen = useRef(keys);
  keysOpen.current = keys;

  useEffect(() => {
    document.title = `${draft.title} · TraceBright`;
  }, [draft.title]);

  // The page over the quotes column lies exactly over it, measured from the column's name at the head.
  const place = useCallback(() => {
    const el = page.current;
    const box = main.current;
    const col = stage.current?.querySelector<HTMLElement>(".colnames .cn-quotes");
    if (!el || !box || !col) return;
    // A narrow screen (quotes.css): the quotes column is gone and the page opens at the right edge.
    if (getComputedStyle(col).display === "none") {
      el.style.left = "";
      el.style.width = "";
      return;
    }
    const b = box.getBoundingClientRect();
    const c = col.getBoundingClientRect();
    el.style.left = `${c.left - b.left}px`;
    el.style.width = `${c.width}px`;
  }, []);
  useLayoutEffect(() => {
    if (open) place();
  }, [open, place]);
  useEffect(() => {
    const box = main.current;
    if (!box || typeof ResizeObserver === "undefined") return;
    const o = new ResizeObserver(() => place());
    o.observe(box);
    return () => o.disconnect();
  }, [place]);

  // Moving about.
  const focusPart = useCallback((id: string, scroll = true) => {
    setCur(id);
    if (scroll) requestAnimationFrame(() => reveal(stage.current, document.getElementById(`block-${id}`)));
  }, []);
  // Opened by a click on what is in view, nothing scrolls; by a key or from a list, the part is brought into view.
  const show = useCallback(
    (next: Open | null, from?: HTMLElement | null, focusPage = true) => {
      if (from !== undefined) trigger.current = from;
      const scroll = !from || !stage.current?.contains(from);
      setOpen(next);
      if (next?.kind === "cite" || next?.kind === "basis") focusPart(next.blockId, scroll);
      if (next?.kind === "flag") {
        const f = latest.current.draft.flags.find((x) => x.flag_id === next.flagId);
        if (f?.block_id) focusPart(f.block_id, scroll);
        else if (f && scroll) requestAnimationFrame(() => reveal(stage.current, document.getElementById(`fl-${f.flag_id}`)));
      }
      if (!focusPage) return;
      requestAnimationFrame(() => {
        const el = page.current;
        if (el && !typing(document.activeElement)) (el.querySelector<HTMLElement>("[data-focus]") ?? el.querySelector<HTMLElement>(".sp-title") ?? el).focus({ preventScroll: true });
      });
    },
    [focusPart],
  );
  const close = useCallback(() => {
    setOpen(null);
    const t = trigger.current;
    trigger.current = null;
    requestAnimationFrame(() => {
      if (t?.isConnected) t.focus({ preventScroll: true });
      else if (latest.current.cur) document.getElementById(`block-${latest.current.cur}`)?.focus({ preventScroll: true });
    });
  }, []);
  const defaultOpen = useCallback((b: Block): Open | null => {
    if (b.citations.length) {
      const miss = b.citations.findIndex((c) => citeState(c) === "review");
      return { kind: "cite", blockId: b.block_id, index: miss >= 0 ? miss : 0 };
    }
    if (b.basis === "practice_lesson") return { kind: "basis", blockId: b.block_id, what: "practice" };
    if (b.basis === "none_identified" && !isNote(b) && !/^1\./.test(b.block_id)) return { kind: "basis", blockId: b.block_id, what: "none" };
    return null;
  }, []);
  const stepFlag = useCallback(
    (dir: 1 | -1) => {
      const { order: list, open: o } = latest.current;
      if (!list.some((f) => !f.resolved)) {
        toast("Nothing left to decide");
        return;
      }
      const at = o?.kind === "flag" ? list.findIndex((f) => f.flag_id === o.flagId) : dir > 0 ? -1 : list.length;
      let k = at;
      for (let n = 0; n < list.length; n++) {
        k = (k + dir + list.length) % list.length;
        if (!list[k].resolved) break;
      }
      setTab("todo");
      show({ kind: "flag", flagId: list[k].flag_id });
    },
    [show],
  );
  const moveCur = useCallback(
    (dir: 1 | -1) => {
      const { blocks: list, cur: c, open: o, draft: d } = latest.current;
      // From a section's heading (after "go to section"), the next part is that section's first.
      const heading = (document.activeElement as HTMLElement | null)?.closest?.("[data-sec]") as HTMLElement | null;
      const sec = heading ? d.sections.find((s) => s.number === Number(heading.dataset.sec)) : undefined;
      let at = list.findIndex((b) => b.block_id === c);
      if (sec?.blocks.length) at = list.findIndex((b) => b.block_id === sec.blocks[0].block_id) - (dir > 0 ? 1 : 0);
      const next = list[at < 0 ? (dir > 0 ? 0 : list.length - 1) : Math.max(0, Math.min(list.length - 1, at + dir))];
      if (!next) return;
      if (o && o.kind !== "finalize" && o.kind !== "finalized") {
        const d = defaultOpen(next);
        if (d) show(d, undefined, false);
        else setOpen(null);
      }
      focusPart(next.block_id);
      requestAnimationFrame(() => document.getElementById(`block-${next.block_id}`)?.focus({ preventScroll: true }));
    },
    [defaultOpen, focusPart, show],
  );

  // Editing in place: the words become the field. Enter keeps, Escape puts back the words from before.
  const startEdit = useCallback(
    (id: string) => {
      if (latest.current.finalized) return;
      const b = latest.current.blocks.find((x) => x.block_id === id);
      if (!b) return;
      editFrom.current = b.text;
      setOpen(null);
      setCur(id);
      setEditing(id);
      requestAnimationFrame(() => reveal(stage.current, document.getElementById(`block-${id}`)));
    },
    [],
  );
  const finishEdit = useCallback(
    (id: string, keep: boolean) => {
      const b = latest.current.blocks.find((x) => x.block_id === id);
      setEditing((e) => (e === id ? null : e));
      if (!b) return;
      if (!keep && b.text !== editFrom.current) rules.current.changeText(id, editFrom.current);
      const text = keep ? b.text : editFrom.current;
      if (!text.trim() && !rules.current.originalText.has(id)) rules.current.remove(id);
      else requestAnimationFrame(() => document.getElementById(`block-${id}`)?.focus({ preventScroll: true }));
    },
    [],
  );

  const act = useMemo<PartActions>(
    () => ({
      focus: (id) => setCur(id),
      openCite(id, index, from) {
        const o = latest.current.open;
        if (o?.kind === "cite" && o.blockId === id && o.index === index) return close();
        show({ kind: "cite", blockId: id, index }, from);
      },
      openFlag: (flagId, from) => show({ kind: "flag", flagId }, from),
      openBasis(id, what, from) {
        if (what === "practice") rules.current.wantLessons();
        show({ kind: "basis", blockId: id, what }, from);
      },
      openDefault(id, from) {
        const b = latest.current.blocks.find((x) => x.block_id === id);
        const d = b && defaultOpen(b);
        if (d) show(d, from);
      },
      edit: startEdit,
      changeText: (id, text) => rules.current.changeText(id, text),
      finishEdit,
      addAfter(id, what) {
        const fresh = rules.current.addAfter(id, what);
        editFrom.current = "";
        setCur(fresh);
        setEditing(fresh);
      },
      restore: (id) => rules.current.restore(id),
      remove(id) {
        rules.current.remove(id);
        const o = latest.current.open;
        if (o && (o.kind === "cite" || o.kind === "basis") && o.blockId === id) setOpen(null);
      },
    }),
    [show, close, defaultOpen, startEdit, finishEdit],
  );

  // Keys: J K part, Enter source, [ ] citation, N P open item, R resolve, E edit, Esc close, ? this list.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.defaultPrevented || e.metaKey || e.ctrlKey || e.altKey) return;
      const t = e.target as HTMLElement;
      if (t.closest?.(".menu, [role='menu'], .cmd")) return;
      const { open: o, cur: c, editing: ed, finalized: fin } = latest.current;
      if (e.key === "Escape") {
        if (keysOpen.current) {
          setKeys(false);
          return;
        }
        if (typing(t)) return;
        if (o) {
          e.preventDefault();
          if (o.kind === "section" && o.back) setOpen(o.back);
          else close();
        }
        return;
      }
      if (ed || typing(t)) return;
      const onControl = Boolean(t.closest?.("button, a, [role='tab'], summary"));
      const key = e.key.length === 1 ? e.key.toLowerCase() : e.key;
      if (key === "?") setKeys((k) => !k);
      else if (key === "j") moveCur(1);
      else if (key === "k") moveCur(-1);
      else if (key === "n") stepFlag(1);
      else if (key === "p") stepFlag(-1);
      else if ((key === "]" || key === "[") && o?.kind === "cite") {
        const b = latest.current.blocks.find((x) => x.block_id === o.blockId);
        if (!b || b.citations.length < 2) return;
        const n = b.citations.length;
        show({ ...o, index: (o.index + (key === "]" ? 1 : -1) + n) % n });
      } else if (key === "r" && o?.kind === "flag" && !fin) {
        const f = latest.current.draft.flags.find((x) => x.flag_id === o.flagId);
        if (!f || f.resolved) return;
        const note = page.current?.querySelector<HTMLTextAreaElement>("textarea.note")?.value.trim() || null;
        rules.current.resolve(f.flag_id, note);
      } else if (key === "e" && c && !fin) startEdit(c);
      else if ((key === "Enter" || key === "o") && !onControl && c) {
        const b = latest.current.blocks.find((x) => x.block_id === c);
        const d = b && defaultOpen(b);
        if (!d) return;
        show(d, document.getElementById(`block-${c}`));
      } else return;
      e.preventDefault();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [moveCur, stepFlag, show, close, startEdit, defaultOpen]);

  const goSection = useCallback((n: number) => {
    const h = document.getElementById(n === 13 ? "sec-sources" : `sec-${n}`);
    const box = stage.current;
    if (!h || !box) return;
    const top = h.getBoundingClientRect().top - box.getBoundingClientRect().top + box.scrollTop - 14;
    box.scrollTo({ top: Math.max(0, top), behavior: prefersReduced() ? "auto" : "smooth" });
    h.focus({ preventScroll: true });
  }, []);
  const goTo = useCallback(
    (id: string) => {
      const o = latest.current.open;
      const b = latest.current.blocks.find((x) => x.block_id === id);
      if (o && b) {
        const d = defaultOpen(b);
        if (d) show(d);
      }
      focusPart(id);
      requestAnimationFrame(() => document.getElementById(`block-${id}`)?.focus({ preventScroll: true }));
    },
    [defaultOpen, focusPart, show],
  );

  const openCount = draft.flags.filter((f) => !f.resolved).length;
  useCommands("review", () => {
    const cmds = [];
    if (openCount) cmds.push({ group: "This draft", label: "Next open item", keys: "N", run: () => stepFlag(1) });
    cmds.push({ group: "This draft", label: "Download Word", run: () => void downloadWord(client, runId, draft.title).catch((e) => toast((e as Error).message)) });
    if (!finalized) cmds.push({ group: "This draft", label: "Finalize…", run: () => show({ kind: "finalize" }) });
    cmds.push({ group: "This draft", label: "Show what is left to do", run: () => setTab("todo") });
    if (r.canReplay) cmds.push({ group: "This draft", label: "Replay how it was made", run: () => navigate({ page: "replay", runId }) });
    cmds.push({ group: "This draft", label: "Keys", keys: "?", run: () => setKeys(true) });
    for (const s of draft.sections) cmds.push({ group: "Go to section", label: `${s.number}  ${s.title}`, run: () => goSection(s.number) });
    cmds.push({ group: "Go to section", label: "Sources and quoted words", run: () => goSection(13) });
    cmds.push({ group: "Move", label: "Next part", keys: "J", run: () => moveCur(1) });
    cmds.push({ group: "Move", label: "Previous part", keys: "K", run: () => moveCur(-1) });
    return cmds;
  });

  // What is open over the quotes column.
  const assistFor = (blockId: string): ReactNode => {
    const b = blockOf(blockId);
    if (!b || !r.offersAssist(b)) return null;
    return (
      <div className="qb-assist">
        <AssistPanel
          state={r.assists.get(blockId)}
          runId={runId}
          added={new Set(b.citations.map((c) => `${c.section_ref}\u0000${c.quote}`))}
          onLook={() => r.lookForSource(blockId)}
          onAdd={(s) => r.addSuggestion(blockId, s)}
          onOpen={(s) => setOpen((o) => ({ kind: "section", ref: s.citation.section_ref, quote: s.citation.quote, back: o }))}
        />
      </div>
    );
  };
  let pageBody: ReactNode = null;
  if (open?.kind === "cite") {
    const b = blockOf(open.blockId);
    if (b && b.citations.length) {
      const i = Math.min(open.index, b.citations.length - 1);
      const p = byKey.get(citationKey(b.citations[i]));
      const firstOpen = (flagsByBlock.get(b.block_id) ?? []).find((f) => !f.resolved) ?? null;
      pageBody = (
        <CitePage
          block={b}
          index={i}
          where={whereOf(b.block_id)}
          nums={numsOf.get(b.block_id) ?? []}
          qualifiers={r.qualifiers}
          daggers={daggers}
          runId={runId}
          alsoCited={Array.from(new Set((p?.uses ?? []).map((u) => u.blockId).filter((id) => id !== b.block_id))).map((id) => ({ blockId: id, where: whereOf(id) }))}
          openFlag={firstOpen}
          finalized={finalized}
          replaced={r.replaced.has(`${b.block_id}#${i}`)}
          onPick={(index) => show({ kind: "cite", blockId: b.block_id, index })}
          onClose={close}
          onDecide={(flagId) => show({ kind: "flag", flagId })}
          onEdit={() => startEdit(b.block_id)}
          onUseWords={(words) => r.takeSourceWords(b.block_id, i, words)}
          onUndoWords={() => r.undoWords(b.block_id, i)}
          onGoTo={goTo}
        />
      );
    }
  } else if (open?.kind === "flag") {
    const f = draft.flags.find((x) => x.flag_id === open.flagId);
    if (f) {
      const b = f.block_id ? blockOf(f.block_id) : undefined;
      pageBody = (
        <FlagPage
          flag={f}
          at={order.findIndex((x) => x.flag_id === f.flag_id)}
          of={order.length}
          where={f.block_id ? whereOf(f.block_id) : null}
          block={b}
          finalized={finalized}
          openLeft={openCount}
          assist={f.type === "missing_reference" && b && !f.resolved ? assistFor(b.block_id) : null}
          onPrev={() => stepFlag(-1)}
          onNext={() => stepFlag(1)}
          onClose={close}
          onResolve={(note) => r.resolve(f.flag_id, note)}
          onReopen={() => r.reopen(f.flag_id)}
          onEdit={() => b && startEdit(b.block_id)}
          onOpenSource={() => b && show({ kind: "cite", blockId: b.block_id, index: Math.max(0, citationFor(f, b)) })}
        />
      );
    }
  } else if (open?.kind === "basis") {
    const b = blockOf(open.blockId);
    if (b) {
      const lesson = r.lessonFor(b);
      pageBody = (
        <BasisPage
          what={open.what}
          block={b}
          where={whereOf(b.block_id)}
          original={r.originalText.get(b.block_id) ?? null}
          lesson={lesson}
          lessonsLoaded={r.lessons !== null}
          lessonDate={r.lessonDate(b)}
          checkedAgain={r.save.rechecked.get(b.block_id) === b.text}
          finalized={finalized}
          openFlag={(flagsByBlock.get(b.block_id) ?? []).find((f) => !f.resolved) ?? null}
          assist={open.what === "none" ? assistFor(b.block_id) : null}
          onClose={close}
          onRestore={() => {
            r.restore(b.block_id);
            close();
          }}
          onEdit={() => startEdit(b.block_id)}
          onDecide={(flagId) => show({ kind: "flag", flagId })}
        />
      );
    }
  } else if (open?.kind === "section") {
    pageBody = <SectionPage sectionRef={open.ref} quote={open.quote} runId={runId} onClose={() => (open.back ? setOpen(open.back) : close())} />;
  } else if (open?.kind === "finalize" && !finalized) {
    pageBody = (
      <FinalizeView
        draft={draft}
        lessons={pendingLessons(r.original, draft)}
        onCancel={close}
        onConfirm={async () => {
          await r.finalize();
          setEditing(null);
          setOpen({ kind: "finalized" });
        }}
      />
    );
  } else if (open?.kind === "finalized" && finalized) {
    pageBody = (
      <>
        <FinalizedView draft={draft} runId={runId} finalizedOn={r.finalizedOn!} learned={r.learned} notice={r.learnNotice} />
        <p className="sp-foot">
          <button type="button" className="btn btn-sm" onClick={close}>
            Close
          </button>
        </p>
      </>
    );
  }
  const openCiteOf = (id: string) => (open?.kind === "cite" && open.blockId === id ? open.index : -1);
  const firstId = blocks[0]?.block_id ?? null;

  // The sources, each once, with their numbered passages.
  const [libraryTitles, setLibraryTitles] = useState<Map<string, string> | null>(() => {
    const kept = keptLibrary(client);
    return kept ? new Map(kept.sources.map((s) => [s.source_id, s.title])) : null;
  });
  const needTitles = !status.sources?.length;
  useEffect(() => {
    if (!needTitles) return;
    let live = true;
    sharedLibrary(client)
      .then((l) => live && setLibraryTitles(new Map(l.sources.map((s) => [s.source_id, s.title]))))
      .catch(() => {});
    return () => {
      live = false;
    };
  }, [client, needTitles]);
  const bySource = useMemo(() => {
    const m = new Map<string, Passage[]>();
    for (const p of list) {
      const id = p.sectionRef.split("#")[0];
      m.set(id, [...(m.get(id) ?? []), p]);
    }
    return Array.from(m.entries());
  }, [list]);
  const sourceTitle = (id: string, first: Passage) =>
    status.sources?.find((s) => s.source_id === id)?.title ?? libraryTitles?.get(id) ?? r.sections.get(first.sectionRef)?.citation.replace(/\s*(§|CRM-|Rule|\d+\.\d+).*$/, "").replace(/,\s*$/, "") ?? id;

  return (
    <>
      <BarMid>
        {finalized ? (
          <span className="state is-final">
            <Icon name="check" />
            Finalized by staff, {r.finalizedOn}
          </span>
        ) : (
          <>
            <Tag>Advisory draft</Tag>
            <span className={`saved save-${r.save.state}`} role="status">
              {r.save.state === "retrying" && <Icon name="warning" />}
              {r.save.state === "saved" && <Icon name="check" />}
              {SAVE_WORDS[r.save.state]}
            </span>
          </>
        )}
      </BarMid>
      <BarActions>
        {finalized ? (
          <WordButton runId={runId} title={draft.title} primary />
        ) : (
          <>
            {openCount > 0 && (
              <button type="button" className="btn btn-primary" onClick={() => stepFlag(1)}>
                Decide items <span className="count num">{openCount}</span>
              </button>
            )}
            <WordButton runId={runId} title={draft.title} />
            <button type="button" className={`btn${openCount === 0 ? " btn-primary" : ""}`} aria-describedby="finalize-what" onClick={() => show({ kind: "finalize" }, document.activeElement as HTMLElement)}>
              Finalize…
            </button>
            <span id="finalize-what" className="visually-hidden">
              Records that staff reviewed this draft and stops editing.
            </span>
          </>
        )}
      </BarActions>
      <div className="qb">
        <nav className="qb-rail" aria-label="Report">
          <Rail
            draft={draft}
            order={order}
            tab={tab}
            onTab={setTab}
            here={here}
            openBySection={openBySection}
            current={open?.kind === "flag" ? open.flagId : null}
            where={whereOf}
            onSection={goSection}
            onFlag={(flagId, from) => show({ kind: "flag", flagId }, from)}
            onNext={() => stepFlag(1)}
            onKeys={() => setKeys(true)}
          />
        </nav>
        <div className="qb-main" ref={main}>
          <main className="qb-stage" id="main" tabIndex={-1} ref={stage} aria-label="The report">
            <article className="qb-paper">
              <header className="qb-head">
                <p className="stamp-row">
                  {finalized ? <Tag kind="done">Finalized</Tag> : <Tag>Advisory draft</Tag>}
                  <span>
                    {finalized ? `By staff on ${r.finalizedOn}` : `Drafted ${shortDate(status.started)}`} · {bySource.length} {bySource.length === 1 ? "source" : "sources"}
                  </span>
                </p>
                <h1 className="qb-title">{draft.title}</h1>
                <Story status={status} draft={draft} replayHref={r.canReplay ? href({ page: "replay", runId }) : null} runId={runId} />
                <Facts r={r} list={list} />
              </header>
              <div className="qb-cols">
                <div className="colnames" aria-hidden="true">
                  <span />
                  <span>Procedure</span>
                  <span className="cn-quotes">Quoted words</span>
                </div>
                {draft.sections.map((s) => (
                  <section key={s.number} className="qb-sec" aria-labelledby={`sec-${s.number}`}>
                    <h2 className="qb-sec-h" id={`sec-${s.number}`} data-sec={s.number} tabIndex={-1}>
                      <span className="qb-sec-n num">{s.number}</span>
                      {s.title}
                    </h2>
                    {s.number === 12 ? (
                      <ItemList order={order} where={whereOf} current={open?.kind === "flag" ? open.flagId : null} onOpen={(id, from) => show({ kind: "flag", flagId: id }, from)} />
                    ) : (
                      s.blocks.map((b) => {
                        const original = r.originalText.get(b.block_id);
                        return (
                          <Part
                            key={b.block_id}
                            block={b}
                            number={numbers.get(b.block_id)}
                            where={whereOf(b.block_id)}
                            nums={numsOf.get(b.block_id) ?? []}
                            qualifiers={r.qualifiers}
                            daggers={daggers}
                            flags={flagsByBlock.get(b.block_id) ?? EMPTY}
                            cur={cur === b.block_id}
                            tabbable={cur ? cur === b.block_id : firstId === b.block_id}
                            openCite={openCiteOf(b.block_id)}
                            editing={editing === b.block_id}
                            finalized={finalized}
                            checkedAgain={r.save.rechecked.get(b.block_id) === b.text}
                            canRestore={original !== undefined && original !== b.text}
                            authorityExpected={s.number !== 1}
                            lessonDate={b.basis === "practice_lesson" ? r.lessonDate(b) : null}
                            offersAssist={r.offersAssist(b)}
                            act={act}
                          />
                        );
                      })
                    )}
                  </section>
                ))}
              </div>
              <section className="qb-sec qb-sources" aria-labelledby="sec-sources">
                <h2 className="qb-sec-h" id="sec-sources" data-sec={13} tabIndex={-1}>
                  <span className="qb-sec-n" />
                  Sources and quoted words
                </h2>
                {bySource.map(([id, ps]) => {
                  const st = r.statusOf(ps[0].sectionRef);
                  return (
                    <div key={id} className="s-src">
                      <h3>{sourceTitle(id, ps[0])}</h3>
                      <p className="s-meta">
                        {st && <StatusTag status={st as SourceStatus} />}
                        <span className="num">{ps.length} quoted</span>
                      </p>
                      <ol className="s-quotes">
                        {ps.map((p) => {
                          const first = p.uses[0];
                          const b = blockOf(first.blockId);
                          const c = b?.citations[first.index] ?? p.citation;
                          const state = citeState(c);
                          return (
                            <li key={p.key} id={`q-${p.n}`}>
                              <Chip n={p.n} state={state} label={chipLabel(c)} dagger={daggers.get(p.sectionRef)} onClick={() => show({ kind: "cite", blockId: first.blockId, index: first.index }, document.activeElement as HTMLElement)} />
                              <div>
                                <b>{chipLabel(c)}</b> {state === "review" && <Tag kind="review">Needs review</Tag>} <span className="s-q">“{c.quote}”</span>{" "}
                                <span className="s-u">
                                  {Array.from(new Set(p.uses.map((u) => u.blockId))).map((bid, i) => (
                                    <span key={bid}>
                                      {i > 0 && ", "}
                                      <button type="button" className="link-btn" onClick={() => goTo(bid)}>
                                        {whereOf(bid)}
                                      </button>
                                    </span>
                                  ))}
                                </span>
                              </div>
                            </li>
                          );
                        })}
                      </ol>
                    </div>
                  );
                })}
              </section>
            </article>
          </main>
          <aside className="qb-page" ref={page} hidden={!pageBody} tabIndex={-1} aria-label={open?.kind === "flag" ? "Open item" : open?.kind === "finalize" || open?.kind === "finalized" ? "Finalize" : "Source"}>
            {pageBody}
          </aside>
        </div>
        {keys && (
          <div className="qb-keys" onClick={() => setKeys(false)}>
            <div className="keys-card" role="dialog" aria-modal="true" aria-labelledby="qb-keys-h" onClick={(e) => e.stopPropagation()}>
              <h2 id="qb-keys-h">
                Keys
                <button type="button" className="btn btn-sm btn-icon" aria-label="Close" autoFocus onClick={() => setKeys(false)}>
                  <Icon name="close" />
                </button>
              </h2>
              <dl>
                {KEY_ROWS.map(([k, w]) => (
                  <div key={w}>
                    <dt>
                      {k.map((x) => (
                        <kbd key={x}>{x}</kbd>
                      ))}
                    </dt>
                    <dd>{w}</dd>
                  </div>
                ))}
              </dl>
            </div>
          </div>
        )}
      </div>
    </>
  );
}

const EMPTY: Flag[] = [];

/** Section 12: every open item, "Check first" then "Then", each a row that opens it; resolved ones after. */
function ItemList({ order, where, current, onOpen }: { order: Flag[]; where: (id: string | null) => string; current: string | null; onOpen: (flagId: string, from: HTMLElement) => void }) {
  const first = new Set(["citation_not_verified", "number_not_in_quote", "conflicting_reference", "outdated_reference"]);
  const groups: [string, Flag[]][] = [
    ["Check first", order.filter((f) => !f.resolved && first.has(f.type))],
    ["Then", order.filter((f) => !f.resolved && !first.has(f.type))],
    ["Resolved", order.filter((f) => f.resolved)],
  ];
  if (order.length === 0) return <p className="qb-none">Nothing to decide</p>;
  return (
    <div className="qb-items">
      {groups.map(([title, items]) =>
        items.length ? (
          <div key={title}>
            <h3 className="fl-g">
              {title} <span className="num">{items.length}</span>
            </h3>
            <ul>
              {items.map((f) => (
                <li key={f.flag_id}>
                  <button type="button" id={`fl-${f.flag_id}`} className={`qb-fl${f.resolved ? " is-done" : ""}${current === f.flag_id ? " is-on" : ""}`} onClick={(e) => onOpen(f.flag_id, e.currentTarget)}>
                    <Icon name={f.resolved ? "check" : FLAG_ICONS[f.type]} />
                    <span>
                      <b>{ITEM_NAMES[f.type]}</b> <span className="qb-quiet">{where(f.block_id)}</span>
                      <span className="fl-t">{flagWords(f.text)}</span>
                      {f.resolved && f.resolution_note && <span className="qb-fl-note">Note: {f.resolution_note}</span>}
                    </span>
                    {f.resolved ? <Tag kind="done">Resolved</Tag> : <Tag kind="flag">To decide</Tag>}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        ) : null,
      )}
    </div>
  );
}
