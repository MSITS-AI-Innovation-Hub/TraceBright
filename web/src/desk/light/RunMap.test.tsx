// The run, drawn: only what the status says, legible with many agents, sparks and flashes only on real change.
import { act, fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { sectionByRef } from "../../api/samples";
import { simulate } from "../../api/simulator";
import type { ResearcherStatus, RunStatus } from "../../api/types";
import type { LiveRun } from "../../hooks/useLiveRun";
import { createStore } from "../../lib/store";
import { sampleDraft } from "../../test/render";
import { currentStage, deriveModel, layout } from "./mapModel";
import { RunMap, runInWords } from "./RunMap";
import { costNote, storyLine } from "./Story";
import researching from "../../../../tests/fixtures/status-researching.json";
import ready from "../../../../tests/fixtures/status-ready.json";

const START = Date.parse("2026-11-27T13:00:00Z");
const at = (s: number) => simulate({ runId: "r", request: "x", model: "m", started: START, speed: 1, now: START + s * 1000, draft: sampleDraft(), sectionOf: sectionByRef });

describe("what the map shows", () => {
  it("follows the stages, writers and researchers the status gives", () => {
    const { status, draft } = at(53);
    const m = deriveModel(status, draft);
    expect(currentStage(m)).toBe("check");
    expect(m.searches).toBe(6);
    expect(m.topics.map((t) => t.parts.length)).toEqual([3, 2, 3]);
    expect(m.writers!.map((w) => w.state)).toEqual(["done", "working", "working", "working", "working", "working"]);
    expect(m.ready).toEqual([1, 2, 6]);
    expect(runInWords(m)).toBe(
      "Search done: 6 searches. Plan done: 3 lines of research. Read done: 8 researchers. Write, working: 6 writers. Check, working: 0 citations checked. 3 of 12 sections written and checked.",
    );
  });

  it("draws less for a run saved before the run was drawn: no writers, no search count it cannot know", () => {
    const m = deriveModel(researching as RunStatus, null);
    expect(m.writers).toBeNull();
    expect(m.stages.read.state).toBe("working");
    expect(m.stages.write.state).toBe("waiting");
    expect(m.searches).toBe(1);
    expect(m.topics.map((t) => t.name)).toEqual(["Federal VR case requirements (34 CFR 361)", "Mississippi rules and code", "Audit independence and the case review manual"]);
    const old = deriveModel(ready as RunStatus, sampleDraft());
    expect(old.ready).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]);
    expect(Object.values(old.stages).map((s) => s.state)).toEqual(["done", "done", "done", "done", "done"]);
  });

  it("says how it was made and about what it cost, from what the run recorded", () => {
    const { status, draft } = at(90);
    expect(storyLine(status, draft!)).toBe("Made in 1 min 25 s for $1.38: 6 searches, 8 researchers, 6 writers, 50 quotes checked");
    expect(costNote(status)).toBe("An estimate from list prices, not the bill: the lead 9¢, researchers 74¢, writers 55¢.");
    expect(costNote({ ...status, usage: { ...status.usage, assist_cost_usd: 0.04 } })).toMatch(/Help on open items since: 4¢\.$/);
    // Nothing about cost when the run has no estimate, or a model has no listed price.
    expect(storyLine({ ...status, usage: null }, draft!)).toBe("Made in 1 min 24 s: 6 searches, 8 researchers, 6 writers, 50 quotes checked");
    // A model with no listed price: the time alone, and no note on cost.
    const unpriced = { ...status, usage: { ...status.usage!, cost_usd: null } };
    expect(storyLine(unpriced, draft!)).toBe("Made in 1 min 25 s: 6 searches, 8 researchers, 6 writers, 50 quotes checked");
    expect(costNote(unpriced)).toBeNull();
    expect(costNote({ ...status, usage: { seconds: 80, cost_usd: null } })).toBeNull();
    expect(storyLine({ ...(ready as RunStatus), activity: undefined }, sampleDraft())).toBeNull();
  });
});

describe("where it sits", () => {
  const many = (): RunStatus => {
    const { status } = at(53);
    const researchers: ResearcherStatus[] = [];
    for (let t = 0; t < 7; t++) for (let p = 1; p <= (t % 3) + 1; p++) researchers.push({ angle: `Topic ${t} (${p} of ${(t % 3) + 1})`, state: "working", sections_read: 3, findings: 2, note: null });
    while (researchers.length < 17) researchers.push({ angle: `Extra ${researchers.length}`, state: "done", sections_read: 1, findings: 0, note: null });
    return { ...status, researchers };
  };

  for (const width of [352, 380, 412]) {
    it(`fits 17 researchers, 6 writers and 12 sections in ${width} pixels without overlap`, () => {
      const lay = layout(deriveModel(many(), null), width);
      const all = [...lay.parts, ...lay.writers, ...lay.cells, lay.lead, lay.check, ...lay.searches];
      for (const p of all) {
        expect(p.x).toBeGreaterThan(78);
        expect(p.x).toBeLessThan(width);
      }
      for (let i = 0; i < lay.parts.length; i++) {
        for (let j = i + 1; j < lay.parts.length; j++) {
          const d = Math.hypot(lay.parts[i].x - lay.parts[j].x, lay.parts[i].y - lay.parts[j].y);
          expect(d).toBeGreaterThanOrEqual(2 * lay.r + 1);
        }
      }
      for (let i = 1; i < lay.cells.length; i++) {
        if (lay.cells[i].y === lay.cells[i - 1].y) expect(lay.cells[i].x - lay.cells[i - 1].x).toBeGreaterThanOrEqual(lay.cellW);
      }
      // Labels sit in their own column, so lines never cross them.
      for (const l of lay.labels) expect(l.x).toBe(0);
      expect(lay.height).toBeLessThan(300);
    });
  }
});

describe("the map moving", () => {
  function mount(seconds: number, still = false) {
    const store = createStore<LiveRun>({ view: at(seconds), error: null, changedAt: 0 });
    const result = render(<RunMap store={store} still={still} />);
    return { store, ...result };
  }

  it("sends a spark to the cells of the sections that just passed their check, and locks them", () => {
    const { store, container } = mount(51);
    expect(container.querySelectorAll(".rm-spark")).toHaveLength(0);
    act(() => store.set({ view: at(53), error: null, changedAt: 1 }));
    expect(container.querySelectorAll(".rm-spark")).toHaveLength(3);
    expect(container.querySelectorAll(".rm-cell.is-ready")).toHaveLength(3);
    // jsdom has no AnimationEvent, so React listens for the prefixed name.
    const spark = container.querySelector(".rm-spark")!;
    act(() => {
      spark.dispatchEvent(new Event("webkitAnimationEnd", { bubbles: true }));
      spark.dispatchEvent(new Event("animationend", { bubbles: true }));
    });
    expect(container.querySelectorAll(".rm-spark")).toHaveLength(2);
  });

  it("flashes the researcher who just found a quote, and nothing on opening", () => {
    const { store, container } = mount(19);
    expect(container.querySelectorAll(".rm-flash")).toHaveLength(0);
    act(() => store.set({ view: at(20), error: null, changedAt: 1 }));
    expect(container.querySelectorAll(".rm-flash")).toHaveLength(1);
  });

  it("is still when drawn for a finished run", () => {
    const { store, container } = mount(51, true);
    act(() => store.set({ view: at(53), error: null, changedAt: 1 }));
    expect(container.querySelectorAll(".rm-spark, .rm-flash")).toHaveLength(0);
  });

  it("names a topic and a writer on focus, and hides the picture from screen readers", () => {
    const { container } = mount(53);
    expect(container.querySelector("svg")).toHaveAttribute("aria-hidden", "true");
    const writer = screen.getByRole("button", { name: /^Writer of sections 4 and 5 \(Roles and responsibilities, Accountability and standards\)\. Writing\./ });
    fireEvent.focus(writer);
    expect(container.querySelector(".rm-tip")).toHaveTextContent("Writer of sections 4 and 5");
    expect(screen.getByRole("button", { name: /^Federal VR case requirements, in 3 parts\. Finished: 12 sections read, 13 quotes found/ })).toBeInTheDocument();
  });
});
