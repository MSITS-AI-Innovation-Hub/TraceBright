// The stage is worked out from the status alone: what is in focus, how each column is drawn, what it says.
import { describe, expect, it } from "vitest";
import { modelLabel, modelsLabel, writtenBy } from "../../api/messages";
import { sectionByRef } from "../../api/samples";
import { simulate } from "../../api/simulator";
import { sampleDraft } from "../../test/render";
import { deriveModel } from "../light/mapModel";
import { columnModes, focusOf, previews, sectionsWords, stageWords, topicViews } from "./stageModel";

const START = Date.parse("2026-11-27T13:00:00Z");
const at = (seconds: number, variant: "fail" | null = null) =>
  simulate({ runId: "r", request: "Draft it", model: "m", started: START, speed: 1, now: START + seconds * 1000, draft: sampleDraft(), sectionOf: sectionByRef, variant });
const stageAt = (seconds: number, variant: "fail" | null = null) => {
  const { status, draft } = at(seconds, variant);
  const model = deriveModel(status, draft);
  const focus = focusOf(model, status);
  return { status, draft, model, focus, modes: columnModes(model, focus), words: stageWords(focus, model) };
};

describe("the stage", () => {
  it("puts the stage in progress in focus, settles those done and leaves those to come as outlines", () => {
    const reading = stageAt(20);
    expect(reading.focus).toBe("read");
    expect(reading.words).toBe("Reading the library: 8 researchers at once");
    expect(reading.modes).toEqual({ search: "done", plan: "done", read: "focus", write: "waiting", check: "waiting", draft: "waiting" });
    const writing = stageAt(60);
    expect(writing.focus).toBe("write");
    expect(writing.words).toBe("Writing the draft: 6 writers at once");
    expect(writing.modes.read).toBe("done");
    expect(writing.modes.draft).toBe("focus");
    const ready = stageAt(90);
    expect(ready.focus).toBe("done");
    expect(Object.values(ready.modes).filter((m) => m === "done")).toHaveLength(5);
  });

  it("says where a run stopped", () => {
    const stopped = stageAt(60, "fail");
    expect(stopped.focus).toBe("failed");
    expect(stopped.words).toBe("Stopped while writing the draft");
  });

  it("gives each researcher what it did last: a quote it found in its own words, or what it read", () => {
    const { model, status } = stageAt(22);
    const topics = topicViews(model, status);
    expect(topics.map((t) => t.rows.length)).toEqual([3, 2, 3]);
    const found = topics.flatMap((t) => t.rows).find((r) => r.last?.kind === "finding")!;
    expect(found.last).toMatchObject({ kind: "finding" });
    const quote = (found.last as { quote: string }).quote;
    expect(sampleDraft().sections.flatMap((s) => s.blocks).flatMap((b) => b.citations).some((c) => c.quote.startsWith(quote.slice(0, 40)))).toBe(true);
    expect(topics[0].rows.some((r) => r.part.state === "waiting" && r.last === null)).toBe(true);
  });

  it("previews each written section by its title and first line", () => {
    const { draft } = stageAt(60);
    const pre = previews(draft);
    expect(pre.get(1)?.title).toBe("Title and owner");
    expect(pre.get(1)?.first).toMatch(/^Routine Case Review of OVR and OVRB Cases/);
    expect(pre.has(3)).toBe(false);
    expect(sectionsWords([1, 2, 6])).toBe("Sections 1, 2 and 6");
    expect(sectionsWords([7])).toBe("Section 7");
  });

  it("names every model the engine offers, and one from its id when the page does not list it", () => {
    expect(
      ["us.anthropic.claude-sonnet-4-6", "us.anthropic.claude-opus-4-6-v1", "us.anthropic.claude-opus-4-5-20251101-v1:0", "us.anthropic.claude-sonnet-4-5-20250929-v1:0", "us.anthropic.claude-haiku-4-5-20251001-v1:0"].map(modelLabel),
    ).toEqual(["Claude Sonnet 4.6", "Claude Opus 4.6", "Claude Opus 4.5", "Claude Sonnet 4.5", "Claude Haiku 4.5"]);
    expect(modelLabel("us.anthropic.claude-opus-4-7-20270101-v1:0")).toBe("Claude Opus 4.7");
    expect(modelLabel("something-else")).toBe("something-else");
  });

  it("says plainly when more than one model wrote a draft", () => {
    const opus = "us.anthropic.claude-opus-4-6-v1";
    const sonnet = "us.anthropic.claude-sonnet-4-6";
    expect(writtenBy({ model: sonnet, models: [opus, sonnet] }, null)).toBe("Claude Opus 4.6 and Claude Sonnet 4.6");
    expect(writtenBy({ model: sonnet, models: [sonnet] }, null)).toBe("Claude Sonnet 4.6");
    // A draft saved before the list was kept: the run's list, else the one model named.
    expect(writtenBy({ model: sonnet }, { model: sonnet, models: [opus, sonnet] })).toBe("Claude Opus 4.6 and Claude Sonnet 4.6");
    expect(writtenBy({ model: opus }, { model: opus })).toBe("Claude Opus 4.6");
    // While a run works: those that have written, and the one working now.
    expect(modelsLabel([opus], sonnet)).toBe("Claude Opus 4.6 and Claude Sonnet 4.6");
    expect(modelsLabel([], null)).toBe("the default model");
  });

  it("follows a run that switched model: the notice, the model working now, and both on the draft", () => {
    const run = (s: number) => simulate({ runId: "r", request: "x", model: "us.anthropic.claude-sonnet-4-6", started: START, speed: 1, now: START + s * 1000, draft: sampleDraft(), sectionOf: sectionByRef, variant: "switch" });
    expect(run(20).status.model).toBe("us.anthropic.claude-opus-4-6-v1");
    expect(run(20).status.models).toEqual(["us.anthropic.claude-opus-4-6-v1"]);
    const end = run(90);
    expect(end.status.notices.map((n) => n.message)).toContain("Claude Opus 4.6 reached this account's daily limit, so Claude Sonnet 4.6 finished this draft.");
    expect(end.status.model).toBe("us.anthropic.claude-sonnet-4-6");
    expect(writtenBy(end.draft, end.status)).toBe("Claude Opus 4.6 and Claude Sonnet 4.6");
    expect(end.status.usage!.models).toEqual(["us.anthropic.claude-opus-4-6-v1", "us.anthropic.claude-sonnet-4-6"]);
  });
});
