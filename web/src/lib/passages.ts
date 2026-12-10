// One number for each quoted passage. The same section and the same quoted words (each run of white space taken as
// one space, the ends trimmed) are one passage, numbered 1, 2, 3 in the order it first appears: sections 1 to 12,
// the parts of each in order, each part's citations in order. A passage cited again keeps its number. The Word file
// numbers them by the same rule (export/numbering.py); src/test/fixtures/passage-numbers.json pins both.
import type { Citation, Draft } from "../api/types";

export const passageKey = (sectionRef: string, quote: string) => `${sectionRef}\u0000${quote.replace(/\s+/g, " ").trim()}`;

export const citationKey = (c: Pick<Citation, "section_ref" | "quote">) => passageKey(c.section_ref, c.quote);

export interface PassageUse {
  blockId: string;
  /** The citation's place among the part's citations. */
  index: number;
}

export interface Passage {
  n: number;
  key: string;
  sectionRef: string;
  /** The first citation of the passage, for its label and quoted words. */
  citation: Citation;
  /** Every part citing it, in reading order. */
  uses: PassageUse[];
}

/** The draft's passages in number order, each with the parts that cite it. */
export function passages(draft: Draft): Passage[] {
  const out: Passage[] = [];
  const byKey = new Map<string, Passage>();
  for (const section of [...draft.sections].sort((a, b) => a.number - b.number)) {
    for (const block of section.blocks) {
      block.citations.forEach((c, index) => {
        const key = citationKey(c);
        let p = byKey.get(key);
        if (!p) {
          p = { n: out.length + 1, key, sectionRef: c.section_ref, citation: c, uses: [] };
          out.push(p);
          byKey.set(key, p);
        }
        p.uses.push({ blockId: block.block_id, index });
      });
    }
  }
  return out;
}

/** Each passage's number, by its key. */
export function passageNumbers(draft: Draft): Map<string, number> {
  return new Map(passages(draft).map((p) => [p.key, p.n]));
}
