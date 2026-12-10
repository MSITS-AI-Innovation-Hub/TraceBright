import { describe, expect, it } from "vitest";
import { findQuote } from "../lib/quote";
import { sampleDraft } from "../test/render";
import { sectionByRef, suggestSources } from "./samples";

describe("sample mode's look for a source", () => {
  it("suggests only quotes that are in their stored section word for word, at most three", () => {
    const blocks = sampleDraft().sections.flatMap((s) => s.blocks);
    let some = 0;
    for (const b of blocks) {
      const answer = suggestSources(b.text, b.citations.map((c) => c.section_ref));
      expect(answer.suggestions.length).toBeLessThanOrEqual(3);
      if (answer.suggestions.length) some += 1;
      else expect(answer.notice).toBe("No stored source supports this step. It stays marked for staff.");
      for (const s of answer.suggestions) {
        expect(findQuote(sectionByRef(s.citation.section_ref)!.text, s.citation.quote)).not.toBeNull();
        expect(s.citation.quote.length).toBeLessThanOrEqual(200);
      }
    }
    expect(some).toBeGreaterThan(3);
    const names = blocks.filter((b) => b.basis === "none_identified" && suggestSources(b.text, []).suggestions.length).map((b) => b.block_id);
    console.log("parts with suggestions:", names.join(" "));
  });
});
