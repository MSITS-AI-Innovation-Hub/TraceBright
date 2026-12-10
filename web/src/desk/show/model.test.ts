// The run screen's picture, worked out from the status: every element from a field the status carries, and
// nothing drawn from a field an older run lacks.
import { describe, expect, it } from "vitest";
import { sectionByRef } from "../../api/samples";
import { bare, simulate, type Variant } from "../../api/simulator";
import type { Activity, RunStatus } from "../../api/types";
import { sampleDraft } from "../../test/render";
import { cardAt, citedIn, programme } from "./card";
import { layout, libraryRows, searchedRefs, tickAt } from "./library";
import {
  caption,
  emptyJournal,
  phaseOf,
  pointOf,
  prune,
  record,
  researcherRows,
  researchersHead,
  rowForm,
  searchLine,
  sectionViews,
  strip,
  tallies,
  topicOf,
  type Journal,
} from "./model";
import { allot, pack } from "./pack";

const START = Date.parse("2026-11-28T13:00:00Z");
const run = (seconds: number, variant: Variant | null = null) =>
  simulate({ runId: "r", request: "Draft it", model: "m", started: START, speed: 1, now: START + seconds * 1000, draft: sampleDraft(), sectionOf: sectionByRef, variant, kept: 10_000 });

/** What a page that watched the whole run, asking once a second, would have seen by `seconds`. */
function watched(seconds: number, variant: Variant | null = null): { status: RunStatus; j: Journal } {
  let j = emptyJournal();
  for (let t = 0; t <= seconds; t += 1) j = record(j, run(t, variant).status, null, t, t === 0);
  const { status } = run(seconds, variant);
  return { status, j: record(j, status, null, seconds, false) };
}

describe("where the run is", () => {
  it("follows the stage at work, and the state on runs saved before stages", () => {
    expect(phaseOf(run(0).status)).toBe("queued");
    expect(phaseOf(run(1.2).status)).toBe("search");
    expect(phaseOf(run(20).status)).toBe("read");
    expect(phaseOf(run(60).status)).toBe("write");
    expect(phaseOf(run(81).status)).toBe("check");
    expect(phaseOf(run(90).status)).toBe("ready");
    expect(phaseOf(run(70, "fail").status)).toBe("stopped");
    const old = { ...run(20).status, stages: undefined };
    expect(phaseOf(old)).toBe("read");
  });
});

describe("what the page has seen", () => {
  it("knows a live event when the status brought it, and those there when it opened as past", () => {
    const first = run(10).status;
    let j = record(emptyJournal(), first, null, 10, true);
    expect(j.events.every((e) => e.seen === e.t)).toBe(true);
    const later = run(14).status;
    j = record(j, later, null, 15, false);
    const fresh = j.events.filter((e) => e.t > 10);
    expect(fresh.length).toBeGreaterThan(0);
    expect(fresh.every((e) => e.seen === 15)).toBe(true);
  });

  it("forgets what came after the moment a replay is moved back to", () => {
    const { j } = watched(40);
    const back = prune(j, 12);
    expect(back.events.every((e) => e.seen <= 12)).toBe(true);
    expect(back.events.length).toBeLessThan(j.events.length);
  });
});

describe("the left column", () => {
  it("says the searches and the sections they reached in one line, and only what an older run says", () => {
    expect(searchLine(run(0).status, emptyJournal())).toBeNull();
    const { status, j } = watched(2.2);
    expect(status.search_hits).toHaveLength(24);
    expect(searchLine(status, j)).toBe("6 searches · 24 sections");
    const old = bare(run(2.2).status);
    expect(searchLine(old, j)).toBe("6 searches");
  });

  it("knows the sections the searches reached: the status's list, or on older runs the one each search names", () => {
    expect(searchedRefs(run(1.2).status)).toEqual([]);
    expect(searchedRefs(run(2.2).status)).toHaveLength(24);
    const old: RunStatus = { ...bare(run(2.2).status), activity: [{ time: "", kind: "search", who: "TraceBright", text: "Searched", section_ref: "a#1" } as Activity] };
    expect(searchedRefs(old)).toEqual(["a#1"]);
  });

  it("gives each researcher its sections read and lit, its quotes found and refused, and its time", () => {
    const { status, j } = watched(30);
    const rows = researcherRows(status, j, 30, false);
    expect(rows).toHaveLength(8);
    const federal = rows[2];
    expect(federal.name).toBe("Federal VR case requirements (3 of 3)");
    expect(federal.tiles.map((t) => t.ref)).toEqual(status.researchers[2].read_refs);
    expect(federal.tiles.filter((t) => t.lit).map((t) => t.ref)).toEqual(status.researchers[2].found_refs!.filter((r) => status.researchers[2].read_refs!.includes(r)));
    expect(federal.refused).toBe(status.researchers[2].refused);
    expect(federal.state).toBe("handed");
    expect(federal.since).toBeGreaterThan(0);
    const done = rows.find((r) => r.state === "done")!;
    expect(done.took).toBeGreaterThan(0);
  });

  it("draws an older run's tiles from what it did, and leaves its refusals unsaid", () => {
    const status = bare(run(30).status);
    const j = record(emptyJournal(), status, run(30).status.activity!, 30, true);
    const rows = researcherRows(status, j, 30, false);
    expect(rows.every((r) => r.refused === null)).toBe(true);
    const federal = rows[2];
    expect(federal.tiles.length).toBeGreaterThan(0);
    expect(federal.tiles.some((t) => t.lit)).toBe(true);
  });

  it("puts the parts of a topic on one row when the researchers do not fit, and says how many", () => {
    const { status, j } = watched(30, "many");
    expect(status.researchers).toHaveLength(18);
    expect(rowForm(status, 8, 13)).toEqual({ form: "topics", byTopic: true, shown: 3 });
    const rows = researcherRows(status, j, 30, true);
    expect(rows.map((r) => [r.name, r.parts])).toEqual([
      ["Federal VR case requirements", 6],
      ["Mississippi rules and code", 6],
      ["Audit independence and the case review manual", 6],
    ]);
    expect(rows[0].found).toBe(status.researchers.filter((r) => topicOf(r.angle) === rows[0].name).reduce((n, r) => n + r.findings, 0));
    // Seven researchers fit as they are; a run with more topics than rows is drawn a line a row.
    expect(rowForm(run(30).status, 8, 13).form).toBe("full");
    expect(rowForm(status, 2, 13).form).toBe("compact");
  });

  it("marks a researcher that stopped, and the run goes on", () => {
    const { status, j } = watched(40, "lost");
    const rows = researcherRows(status, j, 40, false);
    const lost = rows.find((r) => r.name === "Mississippi rules and code (2 of 2)")!;
    expect(lost.state).toBe("failed");
    expect(lost.stopped).toBe(1);
    expect(phaseOf(status)).toBe("read");
    expect(researchersHead(run(46, "lost").status).sub).toBe("1 stopped");
  });
});

describe("the two counts", () => {
  it("count the quotes found and refused as the status does, and never invent a refusal", () => {
    const { status, j } = watched(30);
    const t = tallies(status, null, j);
    expect(t.quotes).toBe(status.quotes_found);
    expect(t.refused).toBe(status.quotes_refused);
    expect(t.refused).toBeGreaterThan(0);
    expect(tallies(run(30, "clean").status, null, j).refused).toBe(0);
    const old = bare(run(30).status);
    const o = tallies(old, null, j);
    expect(o.refused).toBeNull();
    expect(o.quotes).toBe(old.researchers.reduce((n, r) => n + r.findings, 0));
  });

  it("count the citations of delivered sections when the status has not yet", () => {
    const { status, draft } = run(60);
    const zero = { ...status, citations_checked: 0, citations_verified: 0 };
    const t = tallies(zero, draft, emptyJournal());
    expect(t.checked).toBe(draft!.sections.flatMap((s) => s.blocks).flatMap((b) => b.citations).length);
  });
});

describe("the draft's twelve sections", () => {
  it("shows each section as its writer is: writing, sent back by code, checking, written with its marks", () => {
    const { status, draft } = run(54.5);
    const s = sectionViews(status, draft, phaseOf(status), 54.5);
    expect(s.map((x) => x.state)).toEqual(["ready", "ready", "last3", "back", "back", "ready", "writing", "writing", "writing", "writing", "writing", "writing"]);
    expect(s[3].since).toBeCloseTo(54.5 - 45.2, 0);
    expect(s[0].blocks.length).toBeGreaterThan(0);
    const seven = sectionViews(run(70.5).status, run(70.5).draft, "write", 70.5)[6];
    expect(seven.state).toBe("ready");
    expect(seven.bad).toBe(1);
    expect(seven.cites).toBeGreaterThan(20);
  });

  it("infers a writer sent back on an older run only from its citations, and holds section 12 for last", () => {
    const status = bare(run(54.5).status);
    const s = sectionViews(status, run(54.5).draft, "write", 54.5);
    expect(s[3].state).toBe("writing");
    const late = run(76.5);
    const twelve = sectionViews(late.status, late.draft, "write", 76.5)[11];
    expect(twelve.state).toBe("checking");
    const ready = run(90);
    const last = sectionViews(ready.status, ready.draft, "ready", 90)[11];
    expect(last.state).toBe("ready");
    expect(last.items).toBe(ready.draft!.flags.filter((f) => !f.resolved).length);
  });

  it("says a stopped draft's unwritten sections are not written", () => {
    const { status, draft } = run(70, "fail");
    const s = sectionViews(status, draft, "stopped", 70);
    expect(s.filter((x) => x.state === "ready").map((x) => x.n)).toEqual([1, 2, 4, 5, 6]);
    expect(s.filter((x) => x.state === "unwritten")).toHaveLength(7);
    expect(status.error!.saved).toMatch(/Sections 1, 2, 4, 5 and 6 were written and checked before the draft stopped/);
  });
});

describe("the line about now and the strip", () => {
  it("says the last check as it goes, and only what the recipe has", () => {
    const { status } = run(81);
    const t = tallies(status, null, emptyJournal());
    expect(caption("check", status, t)).toEqual({ a: "One more read of the whole draft", b: "claim check: 16 of 34 parts · editor reading" });
    const aws = { ...status, review: { parts: null, parts_checked: 0, editor: "off" as const } };
    expect(caption("check", aws, t).b).toBe("code checks every quote");
    const old = { ...status, review: undefined };
    expect(caption("check", old, t).b).toBe("an editor, a claim check, then every quote");
    expect(caption("ready", run(90).status, tallies(run(90).status, null, emptyJournal())).b).toBe("49 of 50 quotes found word for word");
  });

  it("draws each stage from its start and end, the current one in progress, and where the run ended", () => {
    const live = strip(run(30).status, "read", 30);
    expect(live.stages.map((s) => s.label)).toEqual(["Search 2 s", "Plan 1 s", "Read 0:28"]);
    expect(live.stages.at(-1)!.on).toBe(true);
    expect(live.researchers).toHaveLength(8);
    const done = strip(run(90).status, "ready", 90);
    expect(done.finish).toEqual({ kind: "ready", at: 84.5 });
    expect(done.stages.every((s) => !s.on)).toBe(true);
  });
});

describe("the card", () => {
  it("shows each hand-in as it comes, holds it, then quotes found earlier, labelled so", () => {
    const { status, j } = watched(30);
    const items = programme(j);
    expect(items[0].kind).toBe("request");
    expect(items[1].kind).toBe("plan");
    const hands = items.filter((i) => i.kind === "hand");
    expect(hands.length).toBeGreaterThan(5);
    const first = hands[0];
    const cited = citedIn(null, []);
    expect(cardAt(items, j, first.show + 0.5, false, cited)).toBe(first);
    // Nothing new for a while: one quote found earlier at a time, never one not yet found.
    const quiet = prune(j, 50);
    const rest = cardAt(items, { ...quiet, events: j.events }, 50, false, cited);
    expect(rest.kind).toBe("reel");
    if (rest.kind === "reel") expect(rest.f.seen).toBeLessThanOrEqual(rest.show);
    expect(status.state).toBe("researching");
  });

  it("passes over a hand-in it could not show in time, and shows each group of sections that lands", () => {
    const { j } = watched(75);
    const items = programme(j);
    const lands = items.filter((i) => i.kind === "land");
    expect(lands.length).toBeGreaterThan(0);
    expect(lands.every((l) => l.kind === "land" && !l.sections.includes(3) && !l.sections.includes(12))).toBe(true);
    for (let i = 1; i < items.length; i++) expect(items[i].show).toBeGreaterThanOrEqual(items[i - 1].show);
  });

  it("says where a quote found earlier is cited once its section is written", () => {
    const { status, draft } = run(70.5);
    const { j } = watched(70.5);
    const cited = citedIn(draft, status.sections_ready!);
    const quoted = j.events.filter((e) => e.a.kind === "finding" && cited(e));
    expect(quoted.length).toBeGreaterThan(0);
    expect(cited(quoted[0])!.section).toBeGreaterThan(0);
  });

  it("takes the point a finding makes without the citation the engine puts first", () => {
    expect(pointOf({ time: "", kind: "finding", who: "a", text: "34 CFR 361.42: The unit must assess.", citation: "34 CFR 361.42" })).toBe("The unit must assess.");
  });
});

describe("the draft's marks", () => {
  const blocks = (n: number, each: number) => Array.from({ length: n }, (_, i) => ({ id: `b${i}`, marks: Array(each).fill("ok") as ("ok" | "bad")[] }));

  it("lays the marks into the lines a section has, smaller when they would not fit, and counts what is left", () => {
    expect(pack(blocks(3, 2), 300, 1)).toMatchObject({ size: "full", hidden: 0 });
    expect(pack(blocks(3, 2), 300, 1).lines).toHaveLength(1);
    expect(pack(blocks(12, 3), 260, 2).size).toBe("small");
    const crowded = pack(blocks(40, 4), 200, 2);
    expect(crowded.lines).toHaveLength(2);
    const shown = crowded.lines.flat().reduce((n, p) => n + p.marks.length, 0);
    expect(shown + crowded.hidden).toBe(160);
    expect(crowded.hidden).toBeGreaterThan(0);
  });

  it("gives every section one line, and the long ones more when there is room", () => {
    expect(allot(12)).toEqual(Array(12).fill(1));
    const lines = allot(18);
    expect(lines.reduce((a, b) => a + b, 0)).toBe(18);
    expect(lines[6]).toBeGreaterThan(lines[0]);
    expect(lines[2]).toBeGreaterThan(lines[0]);
  });
});

describe("the library block", () => {
  it("lays every section of the library out once, shelf by shelf, as large as the space allows", () => {
    const rows = libraryRows(
      [
        { source_id: "mdrs", jurisdiction: "mdrs", kind: "manual", section_count: 3 },
        { source_id: "cfr", jurisdiction: "federal", kind: "rule", section_count: 5 },
      ] as never,
      null,
    );
    expect(rows.map((r) => r.source_id)).toEqual(["cfr", "mdrs"]);
    const box = layout(rows, 360, 234);
    expect(box.pitch).toBe(16);
    expect(box.start.get("mdrs")).toBe(7);
    expect(tickAt(box, 1)).toEqual({ x: 16, y: 0 });
    expect(layout([{ source_id: "big", sections: 6484 }], 360, 234).pitch).toBe(2);
  });
});
