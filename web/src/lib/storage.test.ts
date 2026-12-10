import { describe, expect, it } from "vitest";
import { clearKey } from "../api/client";
import { sampleDraft } from "../test/render";
import { forgetRun, keepDraft, keptDraft, originalKey, pendingKey, sweepDrafts } from "./storage";

const DAY = 86_400_000;

describe("draft copies in this browser", () => {
  it("are kept for seven days and then removed", () => {
    const now = Date.now();
    keepDraft(pendingKey("r1"), sampleDraft(), now - 6 * DAY);
    keepDraft(originalKey("r2"), sampleDraft(), now - 8 * DAY);
    localStorage.setItem(originalKey("r3"), JSON.stringify(sampleDraft()));
    sweepDrafts(now);
    expect(keptDraft(pendingKey("r1"), now)?.title).toBe(sampleDraft().title);
    expect(localStorage.getItem(originalKey("r2"))).toBeNull();
    expect(localStorage.getItem(originalKey("r3"))).toBeNull();
  });

  it("go when a run is finalized, and all go when the key is cleared", () => {
    keepDraft(pendingKey("r1"), sampleDraft());
    keepDraft(originalKey("r1"), sampleDraft());
    keepDraft(originalKey("r2"), sampleDraft());
    forgetRun("r1");
    expect(localStorage.getItem(pendingKey("r1"))).toBeNull();
    expect(localStorage.getItem(originalKey("r1"))).toBeNull();
    expect(localStorage.getItem(originalKey("r2"))).not.toBeNull();
    clearKey();
    expect(localStorage.getItem(originalKey("r2"))).toBeNull();
    expect(localStorage.getItem("tracebright.key")).toBeNull();
  });
});
