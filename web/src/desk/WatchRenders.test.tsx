// The live parts (clock, counts, the earlier stage, kept behind ?legacy=1) update every second without the
// document rendering again.
import { act, screen } from "@testing-library/react";
import { memo } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { renderWith, sampleClient } from "../test/render";

const renders = { sections: 0 };
vi.mock("./Sheet", async (importOriginal) => {
  const real = await importOriginal<typeof import("./Sheet")>();
  const Counted = memo(function Counted(props: Parameters<typeof real.Sections>[0]) {
    renders.sections += 1;
    return <real.Sections {...props} />;
  });
  return { ...real, Sections: Counted };
});

const { RunDesk } = await import("./RunDesk");

describe("streaming without re-rendering the document", () => {
  beforeEach(() => window.history.replaceState(null, "", "/?legacy=1"));
  afterEach(() => {
    vi.useRealTimers();
    window.history.replaceState(null, "", "/");
  });

  it("keeps the document out of the stage, and renders it again only when a section arrives", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: false });
    const client = sampleClient();
    const getRunStatus = vi.spyOn(client, "getRunStatus");
    const { run_id } = await client.startRun({ request: "Draft a procedure for routine case reviews" });
    renderWith(<RunDesk runId={run_id} />, client);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(53_000);
    });
    // About 53 status answers, many of them new (the stage and counts moving), and no document drawn at all.
    expect(getRunStatus.mock.calls.length).toBeGreaterThanOrEqual(48);
    expect(renders.sections).toBe(0);
    await act(async () => {
      screen.getByRole("button", { name: /^Read what is written so far, 3 of 12$/ }).click();
    });
    const before = renders.sections;
    expect(before).toBeGreaterThan(0);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(3000);
    });
    expect(renders.sections).toBe(before);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(4000);
    });
    expect(renders.sections).toBeGreaterThan(before);
  });
});
