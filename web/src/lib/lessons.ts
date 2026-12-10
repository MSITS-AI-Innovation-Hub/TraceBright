// Which staff edits will become lessons, by the server's rule (memory/lessons.py `lessons_from_edits`): one lesson for
// each part of the draft as delivered whose words staff changed by three words or more, in draft order. Parts staff
// added or removed, and the list of sources (section 3, which code builds), are not lessons.
import type { Draft } from "../api/types";
import { stepNumbers } from "./draft";

export interface PendingLesson {
  block_id: string;
  where: string;
  before: string;
  after: string;
  removed: string;
  added: string;
}

/** The words that changed, with the words both versions share at each end taken off. */
export function changedPart(before: string, after: string): { removed: string; added: string } {
  const a = before.trim().split(/\s+/);
  const b = after.trim().split(/\s+/);
  let start = 0;
  while (start < a.length && start < b.length && a[start] === b[start]) start++;
  let end = 0;
  while (end < a.length - start && end < b.length - start && a[a.length - 1 - end] === b[b.length - 1 - end]) end++;
  return {
    removed: a.slice(start, a.length - end).join(" "),
    added: b.slice(start, b.length - end).join(" "),
  };
}

/** Words as the server counts them: runs of letters, digits and underscores, in lower case. */
function wordsOf(text: string): string[] {
  return text.toLowerCase().match(/[\p{L}\p{N}_]+/gu) ?? [];
}

/** At least this many words changed, and a part's edit is a lesson. */
export const MIN_WORDS_CHANGED = 3;
/** The list of sources: built by code from the other sections, never a lesson. */
export const AUTHORITY = 3;

/** How many words differ between two texts, counted by a longest-common-subsequence. */
export function changedWords(before: string, after: string): number {
  const a = wordsOf(before);
  const b = wordsOf(after);
  const row = new Array(b.length + 1).fill(0);
  for (let i = 1; i <= a.length; i++) {
    let diagonal = 0;
    for (let j = 1; j <= b.length; j++) {
      const above = row[j];
      row[j] = a[i - 1] === b[j - 1] ? diagonal + 1 : Math.max(row[j], row[j - 1]);
      diagonal = above;
    }
  }
  const common = row[b.length];
  return Math.max(a.length, b.length) - common;
}

export function pendingLessons(original: Draft | null, current: Draft): PendingLesson[] {
  if (!original) return [];
  const now = new Map<string, string>();
  for (const s of current.sections) for (const b of s.blocks) now.set(b.block_id, b.text);
  const numbers = stepNumbers(current);
  const found: PendingLesson[] = [];
  // The parts of the draft as delivered, in its order; a part staff removed has no words now, and one they added was
  // never delivered, so neither is a lesson.
  for (const section of original.sections) {
    if (section.number === AUTHORITY) continue;
    let heading = section.title;
    for (const block of section.blocks) {
      if (block.heading) heading = block.heading;
      const after = now.get(block.block_id);
      if (after === undefined || changedWords(block.text, after) < MIN_WORDS_CHANGED) continue;
      const step = numbers.get(block.block_id);
      found.push({
        block_id: block.block_id,
        where: step ? `Step ${step}` : heading,
        before: block.text,
        after,
        ...changedPart(block.text, after),
      });
    }
  }
  return found;
}

/** Both texts split as [same start, changed middle, same end], keeping their spacing, to mark what changed. */
export function changeSpans(before: string, after: string): { before: [string, string, string]; after: [string, string, string] } {
  const a = before.match(/\S+|\s+/g) ?? [];
  const b = after.match(/\S+|\s+/g) ?? [];
  let start = 0;
  while (start < a.length && start < b.length && a[start] === b[start]) start++;
  let end = 0;
  while (end < a.length - start && end < b.length - start && a[a.length - 1 - end] === b[b.length - 1 - end]) end++;
  const split = (t: string[]): [string, string, string] => [
    t.slice(0, start).join(""),
    t.slice(start, t.length - end).join(""),
    t.slice(t.length - end).join(""),
  ];
  return { before: split(a), after: split(b) };
}
