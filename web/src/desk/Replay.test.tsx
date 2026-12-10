// Replay of a real run: played back on the same screen as a live run from the saved timeline, labelled as a replay.
import { act, fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { sectionByRef } from "../api/samples";
import { timeline as sampleTimeline } from "../api/simulator";
import type { Client } from "../api/client";
import { liveReadyView, readyView, renderRun, renderWith, sampleClient, sampleDraft } from "../test/render";
import { makePlayer, ReplayDesk } from "./ReplayDesk";

const START = Date.parse("2026-11-26T14:02:10Z");
const saved = () => sampleTimeline({ runId: "r", request: "Draft it", model: "m", started: START, speed: 1, draft: sampleDraft(), sectionOf: sectionByRef });

describe("the replay player", () => {
  it("shows the run as it was at each moment, from the merged snapshots and the activity up to then", () => {
    const tl = saved();
    expect(Object.keys(tl.snapshots[0].status)).toContain("researchers");
    expect(Object.keys(tl.snapshots[5].status).length).toBeLessThan(Object.keys(tl.snapshots[0].status).length);
    const player = makePlayer(tl, liveReadyView());
    player.seek(20);
    let view = player.store.get().view!;
    expect(view.status.state).toBe("researching");
    expect(view.draft).toBeNull();
    expect(view.status.activity!.every((a) => Date.parse(a.time) - START <= 20_000)).toBe(true);
    player.seek(60);
    view = player.store.get().view!;
    expect(view.status.sections_ready).toEqual([1, 2, 6, 4, 5]);
    expect(view.draft!.sections.map((s) => s.number)).toEqual([1, 2, 4, 5, 6]);
    expect(view.status.writers!.map((w) => w.state)).toEqual(["done", "done", "working", "checking", "working", "working"]);
    expect(player.store.get().clock).toBe(60);
    player.seek(10);
    expect(player.store.get().view!.draft).toBeNull();
  });

  it("shows the draft as the agent wrote it, never later staff edits", () => {
    const edited = liveReadyView();
    edited.draft!.sections[6].blocks.find((b) => b.block_id === "7.6")!.text = "Changed by staff later.";
    const player = makePlayer(saved(), edited);
    player.seek(71);
    const step = player.store.get().view!.draft!.sections.find((s) => s.number === 7)!.blocks.find((b) => b.block_id === "7.6")!;
    expect(step.text).toMatch(/^For Service cases/);
    expect(player.ownDraft).toBe(true);
    const older = { ...saved(), draft: undefined };
    const fallback = makePlayer(older, edited);
    fallback.seek(71);
    expect(fallback.store.get().view!.draft!.sections.find((s) => s.number === 7)!.blocks.find((b) => b.block_id === "7.6")!.text).toBe("Changed by staff later.");
    expect(fallback.ownDraft).toBe(false);
  });

  it("holds the finished state for the very end, so it ends on the finished draft", () => {
    const player = makePlayer(saved(), liveReadyView());
    player.seek(player.duration - 0.5);
    expect(player.store.get().view!.status.state).toBe("checking");
    player.seek(player.duration);
    expect(player.store.get().view!.status.state).toBe("ready");
  });
});

describe("the replay screen", () => {
  afterEach(() => vi.useRealTimers());

  it("is labelled as a replay of the run from its date, never as a new run, and can pause, scrub and change speed", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const client = sampleClient();
    renderWith(<ReplayDesk runId="sample-new-procedure" />, client);
    const controls = await screen.findByRole("group", { name: "Replay" });
    expect(screen.getByText("Replay · Nov 26, 2026 · 1x")).toBeInTheDocument();
    expect(screen.queryByText("Drafting…")).toBeNull();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(3000);
    });
    const scrub = within(controls).getByRole("slider", { name: "Replay position" });
    expect(Number((scrub as HTMLInputElement).value)).toBeGreaterThanOrEqual(2);
    await userEvent.click(within(controls).getByRole("button", { name: "Pause the replay" }));
    fireEvent.change(scrub, { target: { value: "71" } });
    expect(await screen.findByText("10 of 12 written")).toBeInTheDocument();
    expect(document.querySelectorAll(".rs-sec.is-ready")).toHaveLength(10);
    // A replay never offers to read along: it is not a run in progress.
    expect(screen.queryByRole("button", { name: /Read what is written so far/ })).toBeNull();
    await userEvent.click(within(controls).getByRole("button", { name: "4x" }));
    expect(within(controls).getByRole("button", { name: "4x" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByText("Replay · Nov 26, 2026 · 4x")).toBeInTheDocument();
    await userEvent.click(within(controls).getByRole("button", { name: "Replay from the start" }));
    expect(await screen.findByText("12 sections")).toBeInTheDocument();
    expect(document.querySelectorAll(".rs-sec.is-ready")).toHaveLength(0);
  });

  it("ends on the finished stage and stays there until the report is asked for", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    window.location.hash = "#/runs/sample-new-procedure/replay";
    renderWith(<ReplayDesk runId="sample-new-procedure" />);
    const controls = await screen.findByRole("group", { name: "Replay" });
    await userEvent.click(within(controls).getByRole("button", { name: "4x" }));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(25_000);
    });
    expect(screen.getByRole("heading", { name: /^Ready/ })).toBeInTheDocument();
    expect(document.querySelectorAll(".rs-sec.is-ready")).toHaveLength(12);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(3000);
    });
    expect(window.location.hash).toBe("#/runs/sample-new-procedure/replay");
    await userEvent.click(screen.getByRole("button", { name: "Open the report" }));
    expect(window.location.hash).toBe("#/runs/sample-new-procedure");
  });

  it("says quietly when the timeline did not keep the draft as first written", async () => {
    const getTimeline = vi.fn(async () => ({ ...saved(), draft: undefined }));
    renderWith(<ReplayDesk runId="sample-new-procedure" />, { ...sampleClient(), getTimeline } as unknown as Client);
    expect(await screen.findByText("draft as it reads now")).toHaveAttribute("title", expect.stringMatching(/The draft as first written was not kept with this run/));
  });

  it("says plainly when a run has no timeline", async () => {
    const getTimeline = vi.fn(async () => {
      throw new Error("This run has no timeline, so it cannot be played back.");
    });
    renderWith(<ReplayDesk runId="old-run" />, { ...sampleClient(), getTimeline, getRun: async () => readyView() } as unknown as Client);
    expect(await screen.findByRole("heading", { name: "This run cannot be replayed" })).toBeInTheDocument();
  });
});

describe("offering a replay", () => {
  it("offers it on a finished run with a timeline, and not on one made before timelines", async () => {
    renderRun(liveReadyView());
    expect(await screen.findByRole("link", { name: "Replay how it was made" }, { timeout: 5000 })).toHaveAttribute("href", "#/runs/sample-new-procedure/replay");
  });

  it("does not offer it on an older run", async () => {
    const getTimeline = vi.fn();
    renderRun(readyView(), { ...sampleClient(), getTimeline } as unknown as Client);
    await screen.findByRole("main", { name: "The report" }, { timeout: 5000 });
    expect(screen.queryByRole("link", { name: "Replay how it was made" })).toBeNull();
    expect(getTimeline).not.toHaveBeenCalled();
  });
});
