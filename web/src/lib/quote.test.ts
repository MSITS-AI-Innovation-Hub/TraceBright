import section from "../../../tests/fixtures/sections/34-cfr-361/361.45.json";
import { closestPassage, findQuote } from "./quote";

const QUOTE =
  "The individualized plan for employment must be reviewed at least once a year by a qualified vocational rehabilitation counselor together with the eligible individual";

describe("closestPassage", () => {
  it("marks the paragraph that shares most of a quote that is not in the section", () => {
    expect(findQuote(section.text, QUOTE)).toBeNull();
    const range = closestPassage(section.text, QUOTE);
    expect(range).not.toBeNull();
    const passage = section.text.slice(range![0], range![1]);
    expect(passage).toMatch(/^\(5\) The individualized plan for employment is reviewed at least annually/);
  });

  it("finds nothing when no paragraph shares half the quote's words", () => {
    expect(closestPassage(section.text, "Quarterly sampling of closed audit files by district")).toBeNull();
  });
});
