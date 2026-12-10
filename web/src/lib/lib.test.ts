import { describe, expect, it } from "vitest";
import { findQuote } from "./quote";
import { changedPart, changedWords, pendingLessons } from "./lessons";
import { applyCheck, chipLabel, draftCounts, needsAttention, reviewOrder } from "./draft";
import { angleWords, flagWords } from "../api/messages";
import { sampleDraft } from "../test/render";

describe("findQuote", () => {
  it("finds the quoted words across different spacing and quote marks", () => {
    const text = "The State unit  must\nmaintain the individual’s record.";
    const range = findQuote(text, "must maintain the individual's record");
    expect(range).not.toBeNull();
    expect(text.slice(range![0], range![1])).toBe("must\nmaintain the individual’s record");
  });

  it("returns null when the words are not there", () => {
    expect(findQuote("Something else entirely.", "reviewed at least once a year")).toBeNull();
  });
});

describe("lessons from edits", () => {
  it("counts changed words", () => {
    expect(changedWords("10 percent of files", "6 files per counselor per quarter")).toBeGreaterThanOrEqual(3);
    expect(changedWords("one, two and three", "one two and three")).toBe(0);
  });

  it("names only edits that change three words or more", () => {
    const original = sampleDraft();
    const edited = sampleDraft();
    const steps = edited.sections[6].blocks;
    const s71 = steps.find((b) => b.block_id === "7.1")!;
    s71.text = s71.text.replace("[sample size — to be set]", "6 files per counselor per quarter");
    s71.edited_by_staff = true;
    const s72 = steps.find((b) => b.block_id === "7.2")!;
    s72.text = s72.text.replace("those parameters.", "those parameters");
    s72.edited_by_staff = true;
    const found = pendingLessons(original, edited);
    expect(found).toHaveLength(1);
    expect(found[0].where).toBe("Step 7.1");
    expect(found[0].added).toBe("6 files per counselor per quarter;");
  });

  it("follows the server: not the list of sources (section 3), and not parts staff added or removed", () => {
    const original = sampleDraft();
    const edited = sampleDraft();
    const authority = edited.sections.find((x) => x.number === 3)!;
    authority.blocks[0].text = `${authority.blocks[0].text} with three more words`;
    const steps = edited.sections[6].blocks;
    // Removed: 7.2 is gone. Added: a new part with new words.
    edited.sections[6].blocks = steps.filter((b) => b.block_id !== "7.2");
    edited.sections[6].blocks.push({ ...steps[0], block_id: "7.new", text: "A step staff wrote from nothing at all." });
    // Changed without the staff flag: still a lesson, as the server counts words, not flags.
    const s71 = edited.sections[6].blocks.find((b) => b.block_id === "7.1")!;
    s71.text = s71.text.replace("[sample size — to be set]", "6 files per counselor per quarter");
    s71.edited_by_staff = false;
    expect(pendingLessons(original, edited).map((l) => l.block_id)).toEqual(["7.1"]);
  });

  it("counts words as the server does: punctuation and case aside, a number with a dot is two words", () => {
    expect(changedWords("Rule 1.1.4 applies.", "rule 1.1.4 applies")).toBe(0);
    expect(changedWords("See 361.45", "See 361.47")).toBe(1);
  });

  it("shows only the part that changed", () => {
    expect(changedPart("a b c d", "a b x y d")).toEqual({ removed: "c", added: "x y" });
  });
});

describe("draft helpers", () => {
  it("shortens long citation labels for chips", () => {
    const label = (l: string) => chipLabel({ label: l, section_ref: "", quote: "", check: "verified", reason: null });
    expect(label("Program Evaluation OVR/OVRB Case Review Manual, CRM-2.1 (Eligible)")).toBe("CRM-2.1");
    expect(label("34 CFR 361.41(b)(1)")).toBe("34 CFR 361.41(b)(1)");
    expect(label("Miss. Admin. Code, Title 32, Part 21, Rule 1.1.4 (Case File Documentation)")).toBe(
      "Title 32, Part 21, Rule 1.1.4",
    );
    expect(label("Program Evaluation OVR/OVRB Case Review Manual, § Introduction")).toBe("Case Review Manual, § Introduction");
    expect(label("GAO Government Auditing Standards, ¶ 3.56 (Application Guidance)")).toBe(
      "Government Auditing Standards, ¶ 3.56",
    );
  });

  it("counts the sample draft's citations and open items", () => {
    const counts = draftCounts(sampleDraft());
    expect(counts).toMatchObject({ citations: 50, verified: 49, needsReview: 1, open: 21 });
  });

  it("treats a step with only verified citations and no flag as not needing review", () => {
    const draft = sampleDraft();
    const step = draft.sections[6].blocks.find((b) => b.block_id === "7.7")!;
    expect(needsAttention(draft, step)).toBe(false);
    const flagged = draft.sections[6].blocks.find((b) => b.block_id === "7.6")!;
    expect(needsAttention(draft, flagged)).toBe(true);
  });
});

describe("review order", () => {
  it("puts what decides whether a step can be relied on first, then follows the document", () => {
    const order = reviewOrder(sampleDraft()).map((f) => f.flag_id);
    expect(order.slice(0, 7)).toEqual(["flag-21", "flag-9", "flag-19", "flag-7", "flag-20", "flag-8", "flag-6"]);
    expect(order.at(-1)).toBe("flag-18");
    expect(order).toHaveLength(21);
  });
});

describe("the server's check laid over the page's draft", () => {
  it("takes the server's marks for unchanged parts and keeps staff decisions made since", () => {
    const local = sampleDraft();
    const checked = sampleDraft();
    const step = (d: typeof local, id: string) => d.sections[6].blocks.find((b) => b.block_id === id)!;
    step(checked, "7.7").citations[0].check = "not_verified";
    checked.flags.push({ ...checked.flags[20], flag_id: "flag-new", block_id: "7.7" });
    local.flags[0] = { ...local.flags[0], resolved: true, resolution_note: "Done." };
    step(local, "7.5").text = "Changed since it was sent.";
    step(checked, "7.5").citations = [];

    const merged = applyCheck(local, checked);
    expect(step(merged, "7.7").citations[0].check).toBe("not_verified");
    expect(step(merged, "7.5").citations.length).toBeGreaterThan(0);
    expect(merged.flags.find((f) => f.flag_id === "flag-1")).toMatchObject({ resolved: true, resolution_note: "Done." });
    expect(merged.flags.map((f) => f.flag_id)).toContain("flag-new");
  });

  it("drops a check flag the server no longer raises, and returns the same draft when nothing changes", () => {
    const local = sampleDraft();
    const checked = sampleDraft();
    checked.flags = checked.flags.filter((f) => f.flag_id !== "flag-21");
    expect(applyCheck(local, checked).flags.map((f) => f.flag_id)).not.toContain("flag-21");
    expect(applyCheck(local, sampleDraft())).toBe(local);
  });
});

describe("plain words", () => {
  it("drops the writer's internal finding numbers from a flag", () => {
    expect(flagWords("The fraud referral process (finding f-39) names a person.")).toBe("The fraud referral process names a person.");
    expect(flagWords("Seen in two places (findings f-3, f-12).")).toBe("Seen in two places.");
    expect(flagWords("The draft (Types of Deficiencies section, finding f-29) cites it.")).toBe(
      "The draft (Types of Deficiencies section) cites it.",
    );
    expect(flagWords("Due 2026-11-26.")).toBe("Due November 26, 2026.");
  });

  it("names the follow-up researchers in plain words", () => {
    expect(angleWords("Sections the sources point to")).toBe("Laws and rules the sources refer to");
    expect(angleWords("Sections the sources point to (2)")).toBe("Laws and rules the sources refer to (part 2)");
    expect(angleWords("Federal case-file requirements")).toBe("Federal case-file requirements");
  });
});
