// Sample mode only: a stand-in for the server's check of staff edits (checks/staff_check.py), so the
// page shows what the API does. Every part whose words or citations changed is checked again: each
// quote must still be in its section, and a verified quote must hold every number the step states.
import type { Block, Citation, Draft, Flag, Section } from "../api/types";
import { findQuote } from "./quote";
import { missingNumbers } from "./numbers";

const key = (c: Citation) => `${c.section_ref}\u0000${c.quote}`;
const cited = (b: Block) => JSON.stringify(b.citations.map((c) => [c.section_ref, c.quote, c.label]));

function recheckBlock(block: Block, agent: Map<string, Citation>, sectionOf: (ref: string) => Section | undefined): Block {
  const checked = block.citations.map((c): Citation => {
    const own = agent.get(key(c));
    if (own && own.check !== "verified" && own.reason !== "number_not_in_quote") return { ...c, check: own.check, reason: own.reason };
    const section = sectionOf(c.section_ref);
    if (!section) return { ...c, check: "not_verified", reason: "section_not_found" };
    return findQuote(section.text, c.quote) ? { ...c, check: "verified", reason: null } : { ...c, check: "not_verified", reason: "quote_not_found" };
  });
  const passed = checked.filter((c) => c.check === "verified").map((c) => c.quote);
  const numbersMissing = passed.length > 0 && missingNumbers(block.text, passed).length > 0;
  return {
    ...block,
    edited_by_staff: true,
    citations: numbersMissing
      ? checked.map((c) => (c.check === "verified" ? { ...c, check: "not_verified", reason: "number_not_in_quote" } : c))
      : checked,
  };
}

/** The number flag code raises for a part, as the server would word it. */
function numberFlag(block: Block): Flag {
  const passed = block.citations.map((c) => c.quote);
  const numbers = missingNumbers(block.text, passed);
  return {
    flag_id: `flag-number-${block.block_id}`,
    type: "number_not_in_quote",
    block_id: block.block_id,
    text: `The step says "${numbers.join(", ")}", but the quoted source text does not.`,
    raised_by: "code",
    resolved: false,
    resolution_note: null,
  };
}

export function recheckEdits(original: Draft, sent: Draft, sectionOf: (ref: string) => Section | undefined): Draft {
  const before = new Map(original.sections.flatMap((s) => s.blocks).map((b) => [b.block_id, b]));
  const agent = new Map(original.sections.flatMap((s) => s.blocks).flatMap((b) => b.citations).map((c) => [key(c), c]));
  const rechecked: Block[] = [];
  const sections = sent.sections.map((s) => ({
    ...s,
    blocks: s.blocks.map((b) => {
      const old = before.get(b.block_id);
      if (old && old.text === b.text && cited(old) === cited(b)) return { ...b, citations: old.citations };
      const block = recheckBlock(b, agent, sectionOf);
      rechecked.push(block);
      return block;
    }),
  }));
  const ids = new Set(rechecked.map((b) => b.block_id));
  const flags = sent.flags.filter((f) => !(f.raised_by === "code" && f.type === "number_not_in_quote" && f.block_id && ids.has(f.block_id) && !f.resolved));
  for (const block of rechecked) {
    if (block.citations.some((c) => c.reason === "number_not_in_quote")) flags.push(numberFlag(block));
  }
  return { ...sent, sections, flags };
}
