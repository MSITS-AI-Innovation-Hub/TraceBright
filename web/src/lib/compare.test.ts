import { describe, expect, it } from "vitest";
import { sectionByRef } from "../api/samples";
import { closestWords, diffWords } from "./compare";

describe("comparing a quote that was not found", () => {
  const text = sectionByRef("34-cfr-361#361.45")!.text;
  const quote =
    "The individualized plan for employment must be reviewed at least once a year by a qualified vocational rehabilitation counselor together with the eligible individual";

  it("finds the closest run of words in the section", () => {
    const at = closestWords(text, quote)!;
    expect(text.slice(at[0], at[1])).toBe(
      "The individualized plan for employment is reviewed at least annually by a qualified vocational rehabilitation counselor and the eligible individual",
    );
  });

  it("marks the words that differ on both sides", () => {
    const at = closestWords(text, quote)!;
    const diff = diffWords(quote, text.slice(at[0], at[1]));
    expect(diff.a.filter((w) => !w.same).map((w) => w.word)).toEqual(["must", "be", "once", "a", "year", "together", "with"]);
    expect(diff.b.filter((w) => !w.same).map((w) => w.word)).toEqual(["is", "annually", "and"]);
  });

  it("finds nothing when the section shares too few words", () => {
    expect(closestWords(text, "Quarterly fire drills are logged by the building warden")).toBeNull();
  });
});
