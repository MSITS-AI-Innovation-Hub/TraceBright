// Counts and lookups over a draft that more than one component needs.
import type { Block, Citation, Draft, Flag } from "../api/types";

export function allBlocks(draft: Draft): Block[] {
  return draft.sections.flatMap((s) => s.blocks);
}

export function openFlags(draft: Draft): Flag[] {
  return draft.flags.filter((f) => !f.resolved);
}

export function flagsForBlock(draft: Draft, blockId: string): Flag[] {
  return draft.flags.filter((f) => f.block_id === blockId && !f.resolved);
}

export function sectionOfBlock(draft: Draft, blockId: string | null): number {
  if (!blockId) return 12;
  const section = draft.sections.find((s) => s.blocks.some((b) => b.block_id === blockId));
  return section ? section.number : 12;
}

export function openFlagsBySection(draft: Draft): Map<number, number> {
  const counts = new Map<number, number>();
  for (const flag of openFlags(draft)) {
    const n = sectionOfBlock(draft, flag.block_id);
    counts.set(n, (counts.get(n) ?? 0) + 1);
  }
  return counts;
}

export interface DraftCounts {
  citations: number;
  verified: number;
  needsReview: number;
  open: number;
  lessons: number;
  edited: number;
}

export function draftCounts(draft: Draft): DraftCounts {
  const cites = allBlocks(draft).flatMap((b) => b.citations);
  return {
    citations: cites.length,
    verified: cites.filter((c) => c.check === "verified").length,
    needsReview: cites.filter((c) => c.check === "not_verified").length,
    open: openFlags(draft).length,
    lessons: draft.lessons_applied.length,
    edited: allBlocks(draft).filter((b) => b.edited_by_staff).length,
  };
}

/** A step needs attention when it has an open flag, a citation that is not verified,
 * or no authority at all. "To review" shows only these. */
export function needsAttention(draft: Draft, block: Block): boolean {
  if (flagsForBlock(draft, block.block_id).length > 0) return true;
  if (block.citations.some((c) => c.check === "not_verified")) return true;
  return block.kind === "step" && block.basis === "none_identified";
}

/** A citation short enough for a chip: "CRM-2.1", "34 CFR 361.41(b)(1)", "Title 32, Part 21, Rule 1.1.4". */
export function chipLabel(citation: Citation): string {
  let label = citation.label.replace(/\s*\([^()]*[A-Za-z]{3,}[^()]*\)\s*$/, "").trim();
  const parts = label.split(", ");
  const dropped: string[] = [];
  while (label.length > 32 && parts.length > 1) {
    dropped.push(parts.shift()!);
    label = parts.join(", ");
  }
  // "§ Introduction" or "¶ 3.56" alone does not say which document: keep a short name for it.
  if (dropped.length && /^(§|¶|p\.)/.test(label)) {
    label = `${dropped[dropped.length - 1].split(" ").slice(-3).join(" ")}, ${label}`;
  }
  return label;
}

/** Step numbers as Word numbers a list: by position among the section's steps. */
export function stepNumbers(draft: Draft): Map<string, string> {
  const numbers = new Map<string, string>();
  for (const section of draft.sections) {
    let n = 0;
    for (const block of section.blocks) {
      if (block.kind === "step") numbers.set(block.block_id, `${section.number}.${++n}`);
    }
  }
  return numbers;
}

/** Where each part sits, as staff find it (the Word file names them the same way): "Step 7.3",
 * "Section 4, item 2", "Section 3, staff note", "Section 8". */
export function places(draft: Draft): Map<string, string> {
  const numbers = stepNumbers(draft);
  const out = new Map<string, string>();
  const isNote = (b: Block) => b.kind === "paragraph" && b.heading === "Staff note";
  for (const section of draft.sections) {
    const others = section.blocks.filter((b) => b.kind !== "step");
    for (const block of section.blocks) {
      if (numbers.has(block.block_id)) out.set(block.block_id, `Step ${numbers.get(block.block_id)}`);
      else if (isNote(block)) {
        const notes = others.filter(isNote);
        out.set(block.block_id, `Section ${section.number}, staff note${notes.length > 1 ? ` ${notes.indexOf(block) + 1}` : ""}`);
      } else if (block.heading) out.set(block.block_id, `Section ${section.number}, ${block.heading}`);
      else if (others.length === 1) out.set(block.block_id, `Section ${section.number}`);
      else {
        const same = others.filter((b) => b.kind === block.kind);
        out.set(block.block_id, `Section ${section.number}, ${block.kind === "bullet" ? "item" : "paragraph"} ${same.indexOf(block) + 1}`);
      }
    }
  }
  return out;
}

export function citedRefs(draft: Draft): string[] {
  return Array.from(new Set(allBlocks(draft).flatMap((b) => b.citations.map((c) => c.section_ref))));
}

const GROUP_ORDER: Flag["type"][] = [
  "citation_not_verified",
  "number_not_in_quote",
  "conflicting_reference",
  "outdated_reference",
  "missing_reference",
  "open_question",
  "thin_coverage",
];

/** The open flags in the order staff should work through them: by group (what decides whether
 * a step can be relied on first), then by where the step sits in the document. */
export function reviewOrder(draft: Draft): Flag[] {
  const position = new Map(allBlocks(draft).map((b, i) => [b.block_id, i]));
  const where = (f: Flag) => (f.block_id && position.has(f.block_id) ? position.get(f.block_id)! : Number.MAX_SAFE_INTEGER);
  const group = (f: Flag) => {
    const i = GROUP_ORDER.indexOf(f.type);
    return i < 0 ? GROUP_ORDER.length : i;
  };
  return openFlags(draft)
    .map((f, i) => ({ f, i }))
    .sort((a, b) => group(a.f) - group(b.f) || where(a.f) - where(b.f) || a.i - b.i)
    .map(({ f }) => f);
}

export interface Trust {
  citations: number;
  verified: number;
  needsReview: number;
  /** Verified citations whose source is not confirmed in force: older editions, working drafts, examples. */
  notInForce: number;
  /** Parts of sections 2 to 11 with no source at all. */
  noSource: number;
  /** Parts staff changed. The server checks their citations again on save. */
  edited: number;
}

export function trustSummary(draft: Draft, sections: Map<string, { status: string } | null>): Trust {
  const blocks = draft.sections.filter((s) => s.number > 1 && s.number < 12).flatMap((s) => s.blocks);
  const cites = allBlocks(draft).flatMap((b) => b.citations);
  return {
    citations: cites.length,
    verified: cites.filter((c) => c.check === "verified").length,
    needsReview: cites.filter((c) => c.check === "not_verified").length,
    notInForce: cites.filter((c) => {
      const s = sections.get(c.section_ref);
      return c.check === "verified" && s != null && s.status !== "in_force";
    }).length,
    noSource: blocks.filter((b) => b.basis === "none_identified" && b.heading !== "Staff note").length,
    edited: allBlocks(draft).filter((b) => b.edited_by_staff && b.heading !== "Staff note").length,
  };
}

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

/** The page's draft with the server's check results laid over it. The server's marks are taken for
 * every part whose words have not changed since it was sent; flags raised by the check follow the
 * server, while staff decisions made since (resolved, notes) are kept. Returns the same object
 * when nothing changes. */
export function applyCheck(local: Draft, checked: Draft): Draft {
  const server = new Map(allBlocks(checked).map((b) => [b.block_id, b]));
  const unchanged = new Set<string>();
  let changed = false;
  const sections = local.sections.map((section) => {
    let touched = false;
    const blocks = section.blocks.map((b) => {
      const s = server.get(b.block_id);
      if (!s || s.text !== b.text) return b;
      unchanged.add(b.block_id);
      if (same(s.citations, b.citations) && s.basis === b.basis) return b;
      touched = true;
      return { ...b, citations: s.citations, basis: s.basis };
    });
    if (!touched) return section;
    changed = true;
    return { ...section, blocks };
  });

  const mine = new Map(local.flags.map((f) => [f.flag_id, f]));
  const theirs = new Set(checked.flags.map((f) => f.flag_id));
  const flags = [
    ...local.flags.filter(
      (f) => theirs.has(f.flag_id) || f.raised_by !== "code" || !f.block_id || !unchanged.has(f.block_id),
    ),
    ...checked.flags.filter((f) => !mine.has(f.flag_id)),
  ];
  if (!same(flags.map((f) => f.flag_id), local.flags.map((f) => f.flag_id))) changed = true;
  return changed ? { ...local, sections, flags } : local;
}
