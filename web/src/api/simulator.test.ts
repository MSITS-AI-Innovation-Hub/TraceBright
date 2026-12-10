// `at(seconds, speed)` is the run after that many of its own seconds, which pass `speed` times as fast.
// The sample run must keep the live contract exactly, so the page built against it works on the engine.
import { describe, expect, it } from "vitest";
import { findQuote } from "../lib/quote";
import { sampleDraft } from "../test/render";
import { sampleFetch, sectionByRef } from "./samples";
import { simulate, TYPICAL_SECONDS } from "./simulator";
import type { RunMode } from "./types";

const START = Date.parse("2026-11-27T13:00:00Z");
const at = (seconds: number, speed = 1) =>
  simulate({ runId: "r", request: "Draft it", model: "m", started: START, speed, now: START + (seconds * 1000) / speed, draft: sampleDraft(), sectionOf: sectionByRef });

describe("the sample run", () => {
  it("shows real work within three seconds and ends ready in about 90", () => {
    expect(at(0).status.state).toBe("queued");
    expect(at(3).status.activity!.length).toBeGreaterThan(0);
    expect(at(3).status.researchers.map((r) => r.angle)).toEqual([
      "Federal VR case requirements (1 of 3)",
      "Federal VR case requirements (2 of 3)",
      "Federal VR case requirements (3 of 3)",
      "Mississippi rules and code (1 of 2)",
      "Mississippi rules and code (2 of 2)",
      "Audit independence and the case review manual (1 of 3)",
      "Audit independence and the case review manual (2 of 3)",
      "Audit independence and the case review manual (3 of 3)",
    ]);
    expect(at(84).status.state).toBe("checking");
    const end = at(89);
    expect(end.status.state).toBe("ready");
    expect(end.status.typical_seconds).toBe(TYPICAL_SECONDS);
    expect(end.status.citations_checked).toBe(50);
    expect(end.status.citations_verified).toBe(49);
    expect(end.draft!.sections).toHaveLength(12);
  });

  it("goes faster with a speed", () => {
    // Four times as fast: the run's 89 seconds pass in about 22 real ones.
    expect(at(89, 4).status.state).toBe("ready");
    expect(Date.parse(at(89, 4).status.updated) - START).toBeLessThan(23_000);
  });

  it("delivers each writer's sections together once checked, 3 (built by code) and 12 last", () => {
    const early = at(50);
    expect(early.status.state).toBe("writing");
    expect(early.draft).toBeNull();
    const first = at(53);
    expect(first.status.sections_ready).toEqual([1, 2, 6]);
    expect(first.draft!.sections.map((s) => s.number)).toEqual([1, 2, 6]);
    const mid = at(71);
    expect(mid.status.sections_ready).toEqual([1, 2, 6, 4, 5, 8, 9, 10, 11, 7]);
    expect(mid.draft!.sections.map((s) => s.number)).toEqual([1, 2, 4, 5, 6, 7, 8, 9, 10, 11]);
    expect(mid.draft!.flags.every((f) => f.block_id && !/^(3|12)\./.test(f.block_id))).toBe(true);
    const step = mid.draft!.sections.find((s) => s.number === 7)!.blocks.find((b) => b.block_id === "7.6")!;
    expect(step.citations.some((c) => c.check === "not_verified")).toBe(true);
    expect(at(89).status.sections_ready).toEqual([1, 2, 6, 4, 5, 8, 9, 10, 11, 7, 3, 12]);
  });

  it("draws the run: five stages, writers with their sections, researchers with start and end", () => {
    const writing = at(53).status;
    expect(writing.stages!.map((s) => `${s.name} ${s.state}`)).toEqual(["search done", "plan done", "read done", "write working", "check working"]);
    expect(writing.stages![0].detail).toBe("6 searches");
    expect(writing.writers!.map((w) => [w.sections.join(","), w.state])).toEqual([
      ["1,2,6", "done"],
      ["4,5", "working"],
      ["7", "working"],
      ["8,9", "working"],
      ["10,11", "working"],
      ["12", "working"],
    ]);
    expect(at(55.5).status.writers![1].state).toBe("checking");
    for (const r of writing.researchers) {
      expect(r.started).toBeTruthy();
      expect(Date.parse(r.ended!)).toBeGreaterThan(Date.parse(r.started!));
    }
    expect(at(1).status.stages![0].state).toBe("working");
    const done = at(89).status;
    expect(done.stages!.every((s) => s.state === "done")).toBe(true);
    expect(done.stages![4].detail).toBe("50 citations checked");
    expect(done.writers!.reduce((n, w) => n + w.citations, 0)).toBe(27);
  });

  it("keeps every activity true, short and in order, at most 60", () => {
    const { status } = at(89);
    const activity = status.activity!;
    expect(activity.length).toBeLessThanOrEqual(60);
    for (let i = 1; i < activity.length; i++) expect(activity[i].time >= activity[i - 1].time).toBe(true);
    for (const a of activity) {
      expect(a.text.length).toBeLessThanOrEqual(140);
      expect(a.text).not.toMatch(/\b(f-\d+|flag-\d+|block_id)\b/);
      if (a.kind === "finding") {
        const section = sectionByRef(a.section_ref!);
        expect(a.quote!.length).toBeLessThanOrEqual(200);
        expect(findQuote(section!.text, a.quote!)).not.toBeNull();
      }
    }
  });

  it("draws each source from positions inside it, lit only where read", () => {
    const { status } = at(45);
    expect(status.sources!.map((s) => s.title)).toEqual(["34 CFR Part 361", "Case Review Manual", "Miss. Code, Ch. 25-65", "Title 32, Part 21"]);
    for (const s of status.sources!) {
      for (const p of [...s.read, ...s.found]) expect(p).toBeLessThan(s.section_count);
      for (const p of s.found) expect(s.read).toContain(p);
      expect(s.found_refs).toHaveLength(s.found.length);
      expect(s.read_refs).toHaveLength(s.read.length);
    }
    const cfr = status.sources![0];
    expect(cfr.found_refs![cfr.found.indexOf(36)]).toBe("34-cfr-361#361.45");
  });

  it("counts what each researcher read and found, and finishes them", () => {
    const { status } = at(50);
    expect(status.researchers.every((r) => r.state === "done")).toBe(true);
    const total = status.researchers.reduce((n, r) => n + r.findings, 0);
    expect(total).toBe(29);
    expect(status.notices).toHaveLength(1);
  });

  it("names the models used, as the server gives them, on the status and the draft", () => {
    const named = (seconds: number) =>
      simulate({ runId: "r", request: "Draft it", model: "m", started: START, speed: 1, now: START + seconds * 1000, draft: sampleDraft(), sectionOf: sectionByRef, mode: "expert", modelNames: ["Sonnet 5.5", "Haiku 5.5"] });
    expect(named(20).status.model_names).toEqual(["Sonnet 5.5", "Haiku 5.5"]);
    const end = named(89);
    expect(end.status.mode).toBe("expert");
    expect(end.draft!.model_names).toEqual(["Sonnet 5.5", "Haiku 5.5"]);
    // An older run names none: the page builds the label from the models' labels.
    expect(at(89).status.model_names).toBeUndefined();
  });

  it("stops while writing when the credit runs out, with the server's short reason and nothing else", () => {
    const run = (seconds: number) =>
      simulate({ runId: "r", request: "Draft it", model: "m", started: START, speed: 1, now: START + seconds * 1000, draft: sampleDraft(), sectionOf: sectionByRef, variant: "credit" });
    expect(run(40).status.state).toBe("researching");
    const { status, draft } = run(60);
    expect(status.state).toBe("failed");
    expect(status.error).toEqual({ code: "out_of_credit", message: "OpenRouter credit has run out. Switch models in Settings.", saved: null, next_step: null });
    expect(status.stages!.find((x) => x.name === "write")!.state).toBe("working");
    expect(status.writers!.every((w) => w.state === "failed")).toBe(true);
    expect(draft).toBeNull();
    // Or while it reads: the researchers at work stop there.
    const early = simulate({ runId: "r", request: "Draft it", model: "m", started: START, speed: 1, now: START + 30_000, draft: sampleDraft(), sectionOf: sectionByRef, variant: "credit-reading" }).status;
    expect(early.state).toBe("failed");
    expect(early.stages!.find((x) => x.name === "read")!.state).toBe("working");
    expect(early.researchers.some((r) => r.state === "failed")).toBe(true);
  });
});

describe("the sample server's modes", () => {
  const ask = async (method: string, path: string, body?: unknown) => {
    const response = await sampleFetch(path, { method, headers: { "x-access-key": "sample" }, body: body === undefined ? undefined : JSON.stringify(body) });
    return response.json();
  };

  it("offers Professional and Expert on the newer models, and on the AWS models once switched", async () => {
    const newer = await ask("GET", "/modes");
    expect(newer.outside).toMatchObject({ allowed: true, on: true });
    expect(newer.modes.map((m: RunMode) => [m.id, m.name, m.line, m.default, m.about_cost_usd])).toEqual([
      ["professional", "Professional", "Everyday use", true, 0.07],
      ["expert", "Expert", "Complex procedures", false, 0.53],
    ]);
    expect(await ask("PUT", "/settings", { outside_models: false })).toEqual({ outside_models: { allowed: true, on: false } });
    const aws = await ask("GET", "/modes");
    expect(aws.modes.map((m: RunMode) => [m.id, m.about_cost_usd])).toEqual([
      ["professional", 0.74],
      ["expert", 1.4],
    ]);
  });

  it("makes a run in the mode asked for, naming its models; an older draft keeps its older id", async () => {
    const { run_id } = await ask("POST", "/runs", { request: "Draft it", mode: "expert" });
    const { status } = await ask("GET", `/runs/${run_id}?part=status`);
    expect(status.mode).toBe("expert");
    expect(status.model_names).toEqual(["Sonnet 5.5", "Haiku 5.5"]);
    const seed = await ask("GET", "/runs/sample-new-procedure");
    expect(seed.status.mode).toBe("quality");
    expect(seed.status.model_names).toBeUndefined();
    expect((await ask("GET", "/runs/sample-earlier-attempt")).status.mode).toBe("balanced");
  });
});
