import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { Client } from "../api/client";
import type { Preflight as Answer } from "../api/types";
import { renderWith, sampleClient } from "../test/render";
import { Preflight } from "./Preflight";

describe("check before a demo", () => {
  it("says in one sentence whether all is ready, then each check with its shape and word", async () => {
    renderWith(<Preflight />);
    expect(await screen.findByText("Ready for a demo, with 1 thing to note below.")).toBeInTheDocument();
    const rows = screen.getAllByRole("listitem");
    expect(rows).toHaveLength(9);
    expect(rows[7]).toHaveTextContent("Drafts being written");
    // Whatever rows the server sends: here the newer models' service has its own.
    expect(rows[8]).toHaveTextContent("OpenRouterAnswering, with credit left.");
    expect(rows[1]).toHaveTextContent("WarningClaude Opus 4.6At its daily limit");
    expect(rows[0].querySelector("svg")).not.toBeNull();
    expect(screen.getByText("3 of 20 runs used today.")).toBeInTheDocument();
  });

  it("names what is wrong when it is not ready, and checks again on request", async () => {
    const answer: Answer = {
      ready: false,
      checks: [
        { name: "The runtime", state: "failed", text: "Did not answer within 10 seconds." },
        { name: "The library", state: "ok", text: "Loaded." },
      ],
      runs_today: 1,
      runs_limit: 20,
    };
    const getPreflight = vi.fn(async () => answer);
    renderWith(<Preflight />, { ...sampleClient(), getPreflight } as Client);
    expect(await screen.findByText("Not ready. The runtime: Did not answer within 10 seconds.")).toBeInTheDocument();
    expect(within(screen.getAllByRole("listitem")[0]).getByText("Failed")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Check again" }));
    expect(getPreflight).toHaveBeenCalledTimes(2);
  });
});

describe("the last check, at once", () => {
  const answer = (checked: string, text = "Loaded."): Answer => ({
    ready: true,
    checks: [{ name: "The library", state: "ok", text }],
    runs_today: 1,
    runs_limit: 20,
    checked,
  });

  it("shows the server's last answer with its time, then checks again behind it when it is not recent", async () => {
    const asked: boolean[] = [];
    let release: () => void = () => {};
    const later = new Promise<void>((done) => (release = done));
    const getPreflight = vi.fn(async ({ fresh = false }: { fresh?: boolean } = {}) => {
      asked.push(fresh);
      if (!fresh) return answer(new Date(Date.now() - 4 * 60_000).toISOString(), "Kept.");
      await later;
      return answer(new Date().toISOString(), "Just now.");
    });
    renderWith(<Preflight />, { ...sampleClient(), getPreflight } as unknown as Client);
    expect(await screen.findByText("Kept.")).toBeInTheDocument();
    expect(screen.getByText("Checked 4 min ago · Checking again…")).toBeInTheDocument();
    release();
    expect(await screen.findByText("Just now.")).toBeInTheDocument();
    expect(screen.getByText("Checked just now")).toBeInTheDocument();
    expect(asked).toEqual([false, true]);
  });

  it("does not check again on opening when the last answer is under half a minute old", async () => {
    const getPreflight = vi.fn(async () => answer(new Date().toISOString()));
    renderWith(<Preflight />, { ...sampleClient(), getPreflight } as unknown as Client);
    expect(await screen.findByText("Checked just now")).toBeInTheDocument();
    await new Promise((r) => setTimeout(r, 30));
    expect(getPreflight).toHaveBeenCalledTimes(1);
  });

  it("says when an answer was made", async () => {
    const { checkedWhen } = await import("./Preflight");
    const now = Date.parse("2026-11-28T15:00:00Z");
    expect(checkedWhen("2026-11-28T14:59:30Z", now)).toBe("Checked just now");
    expect(checkedWhen("2026-11-28T14:50:00Z", now)).toBe("Checked 10 min ago");
    expect(checkedWhen(undefined, now)).toBe("");
  });
});
