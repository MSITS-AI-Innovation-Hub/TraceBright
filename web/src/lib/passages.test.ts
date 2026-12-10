// The passage numbers on screen are the Word file's. The shared fixture (tests/fixtures/passage-numbers.json, which
// export/numbering.py is tested against) pins the sample draft; a small one here pins white space and repeats.
import { describe, expect, it } from "vitest";
import type { Draft } from "../api/types";
import shared from "../../../tests/fixtures/passage-numbers.json";
import fixture from "../test/fixtures/passage-numbers.json";
import { sampleDraft } from "../test/render";
import { citationKey, passageNumbers, passages } from "./passages";

describe("quoted passage numbers", () => {
  it("are the Word file's numbers for the sample draft", () => {
    const draft = sampleDraft();
    const numbers = passageNumbers(draft);
    const got = draft.sections.flatMap((s) => s.blocks).flatMap((b) => b.citations.map((c) => ({ block_id: b.block_id, number: numbers.get(citationKey(c)) })));
    expect(got).toEqual(shared.citations);
    expect(passages(draft).map((p) => ({ number: p.n, section_ref: p.sectionRef, quote: p.citation.quote.replace(/\s+/g, " ").trim() }))).toEqual(shared.passages);
  });

  it("number each distinct passage in reading order, as the Word file does", () => {
    const draft = fixture.draft as unknown as Draft;
    const numbers = passageNumbers(draft);
    const got = Object.fromEntries(
      draft.sections.flatMap((s) => s.blocks).filter((b) => b.citations.length).map((b) => [b.block_id, b.citations.map((c) => numbers.get(citationKey(c)))]),
    );
    expect(got).toEqual(fixture.expected);
    expect(numbers.size).toBe(fixture.count);
  });

  it("walk sections by number, whatever order the draft lists them in", () => {
    const draft = fixture.draft as unknown as Draft;
    const shuffled = { ...draft, sections: [...draft.sections].reverse() };
    expect(passages(shuffled).map((p) => p.key)).toEqual(passages(draft).map((p) => p.key));
  });

  it("keep every part that cites a passage, in reading order", () => {
    const list = passages(fixture.draft as unknown as Draft);
    expect(list[2].uses).toEqual([
      { blockId: "3.b1", index: 1 },
      { blockId: "7.1", index: 0 },
      { blockId: "7.2", index: 0 },
    ]);
    // The sample draft: 50 citations of fewer passages, each numbered once.
    const sample = passages(sampleDraft());
    expect(sample.map((p) => p.n)).toEqual(sample.map((_, i) => i + 1));
    expect(sample.reduce((n, p) => n + p.uses.length, 0)).toBe(50);
  });
});
