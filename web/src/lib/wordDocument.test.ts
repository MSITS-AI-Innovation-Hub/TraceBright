// The sample-mode Word file follows the real one's outline (export/word.py, the Clean copy) and numbers the quoted
// passages as the page does.
import { describe, expect, it } from "vitest";
import { sectionByRef } from "../api/samples";
import { sampleDraft } from "../test/render";
import { passages } from "./passages";
import { wordDocumentHtml } from "./wordDocument";

const doc = (html: string) => new DOMParser().parseFromString(html, "text/html");
const text = (html: string) => doc(html).body.textContent ?? "";
const headings = (html: string) => Array.from(doc(html).querySelectorAll("h1, h2")).map((h) => h.textContent);

describe("the sample Word file", () => {
  it("names the models that made the draft in the facts line", () => {
    const draft = { ...sampleDraft(), model: "us.anthropic.claude-sonnet-4-6", models: ["us.anthropic.claude-opus-4-6-v1", "us.anthropic.claude-sonnet-4-6"], mode: "quality" };
    expect(text(wordDocumentHtml(draft, null, sectionByRef))).toContain("New procedure · Expert · Models: Opus 4.6, Sonnet 4.6 · ");
  });

  it("has the head, the procedure with numbers in brackets, section 12, the two appendices and the key", () => {
    const html = wordDocumentHtml(sampleDraft(), null, sectionByRef);
    expect(headings(html)).toEqual([
      "Routine Case Review of OVR and OVRB Cases",
      ...sampleDraft().sections.map((s) => `${s.number}. ${s.title}`),
      "Appendix A. Sources and quoted words",
      "Appendix B. Parts without a quoted source",
    ]);
    const words = text(html);
    expect(words.startsWith("Advisory draft · not yet finalized.")).toBe(true);
    expect(words).toContain("[▲27]");
    // An older edition carries the dagger; a synthetic example or status not confirmed is a plain number.
    expect(words).toContain("[1†, 2†]");
    expect(words).toMatch(/\[\d+(, \d+)*\]/);
    expect(words).not.toContain("°");
    expect(words).toContain("21items open for staff, section 12");
    expect(words).toContain("Check first: these decide whether a step can be relied on");
    expect(words).toContain("found word for word, Appendix A · [▲n] needs review · † older edition, proposed or repealed: check the current law");
  });

  it("lists every passage once in Appendix A, by the page's numbers", () => {
    const html = wordDocumentHtml(sampleDraft(), null, sectionByRef);
    const appendix = (text(html).split("Appendix A. Sources and quoted words")[1] ?? "").split("Appendix B.")[0];
    for (const p of passages(sampleDraft())) expect(appendix).toContain(`“${p.citation.quote.split(/\s+/).join(" ").slice(0, 40)}`);
    expect(appendix).toContain("▲27");
  });

  it("says finalized and what was still open, and adds the approval", () => {
    const draft = { ...sampleDraft(), state: "finalized" as const };
    const html = wordDocumentHtml(draft, "Nov 27, 2026", sectionByRef);
    expect(text(html).startsWith("Finalized on Nov 27, 2026 by staff review. 21 items were still open.")).toBe(true);
    expect(text(html)).toContain("Approval");
    expect(text(html)).toContain("Staff finalized the draft with these items open.");
  });
});
