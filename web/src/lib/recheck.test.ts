import { sectionByRef } from "../api/samples";
import { sampleDraft } from "../test/render";
import { missingNumbers, numbersIn } from "./numbers";
import { recheckEdits } from "./recheck";

const step = (d: ReturnType<typeof sampleDraft>, id: string) => d.sections.flatMap((s) => s.blocks).find((b) => b.block_id === id)!;

describe("numbers", () => {
  it("leaves out placeholders, citation numbers and codes", () => {
    expect(numbersIn("Within 60 days under 34 CFR 361.41(b)(1) and CRM-2.1; [period — to be set]; § 25-65-9.")).toEqual(["60"]);
    expect(missingNumbers("Within 30 days.", ["must be made within 60 days"])).toEqual(["30"]);
  });
});

describe("the sample check of staff edits", () => {
  it("keeps the agent's check on parts staff did not change", () => {
    const original = sampleDraft();
    const checked = recheckEdits(original, sampleDraft(), sectionByRef);
    expect(step(checked, "7.6").citations).toEqual(step(original, "7.6").citations);
    expect(step(checked, "7.6").edited_by_staff).toBe(false);
  });

  it("passes an edited step whose quotes are still in their sources", () => {
    const sent = sampleDraft();
    step(sent, "7.5").text = "For Eligible cases, the auditor checks eligibility was decided within 60 days.";
    const checked = step(recheckEdits(sampleDraft(), sent, sectionByRef), "7.5");
    expect(checked.edited_by_staff).toBe(true);
    expect(checked.citations.every((c) => c.check === "verified")).toBe(true);
  });

  it("marks an edited step that adds a number the quotes do not hold", () => {
    const sent = sampleDraft();
    step(sent, "7.7").text += " Within 30 days.";
    const checked = step(recheckEdits(sampleDraft(), sent, sectionByRef), "7.7");
    expect(checked.citations.map((c) => c.reason)).toEqual(["number_not_in_quote", "number_not_in_quote"]);
  });

  it("never lets an edit pass a quote the agent's check had refused", () => {
    const sent = sampleDraft();
    step(sent, "7.6").text = "For Service cases, the auditor checks the plan.";
    const checked = step(recheckEdits(sampleDraft(), sent, sectionByRef), "7.6");
    expect(checked.citations.find((c) => c.label === "34 CFR 361.45(d)(5)")).toMatchObject({ check: "not_verified", reason: "quote_not_found" });
  });
});
