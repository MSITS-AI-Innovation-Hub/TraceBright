// The run screen in the page: a live sample run from the request to the report, a run that stops, an older
// run, and the earlier stage behind its switch.
import { act, fireEvent, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { loadSettings } from "../../lib/modes";
import { renderWith, sampleClient } from "../../test/render";
import { RunDesk } from "../RunDesk";

const REQUEST = "Draft a procedure for routine vocational rehabilitation case reviews";

async function pass(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

/** A sample run started with `?case=` on the address, as the sample server reads it. */
async function start(search = "") {
  window.history.replaceState(null, "", `/${search}`);
  const client = sampleClient();
  await loadSettings(client);
  const { run_id } = await client.startRun({ request: REQUEST });
  renderWith(<RunDesk runId={run_id} />, client);
  await pass(0);
  return client;
}

const text = (selector: string) => document.querySelector(selector)?.textContent ?? "";

describe("the run screen", { timeout: 30_000 }, () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => {
    vi.useRealTimers();
    window.history.replaceState(null, "", "/");
  });

  it("draws the run from the request to the report, every number from the status", async () => {
    await start();
    expect(screen.getByRole("heading", { level: 1, name: `“${REQUEST}”` })).toBeInTheDocument();
    expect(screen.getByText("Professional · Model: Haiku 5.5", { selector: ".rs-chip" })).toBeInTheDocument();
    expect(screen.getByText("Request received", { selector: ".rs-ctx span" })).toBeInTheDocument();
    expect(screen.getByText("none handed in yet")).toBeInTheDocument();
    expect(screen.getByText("nothing written yet")).toBeInTheDocument();
    expect(text(".rs-right .rs-hd")).toBe("Draft12 sections");
    expect(document.querySelectorAll(".rs-sec")).toHaveLength(12);

    // The searches: one count line under the library, nothing else.
    await pass(2000);
    expect(screen.getByText("6 searches · 24 sections")).toBeInTheDocument();

    // Reading: a row for each researcher, its sections as tiles, its quotes found and refused.
    await pass(21_000);
    expect(screen.getByText("8 researchers")).toBeInTheDocument();
    expect(document.querySelectorAll(".rs-row")).toHaveLength(8);
    expect(document.querySelectorAll(".rs-tile").length).toBeGreaterThan(8);
    expect(document.querySelectorAll(".rs-tile.is-lit").length).toBeGreaterThan(3);
    expect(Number(text(".rs-tally .rs-num .num"))).toBeGreaterThan(5);
    expect(screen.getByText(/refused by code/)).toBeInTheDocument();
    expect(screen.getByText(/handed in \d+$/)).toBeInTheDocument();

    // Writing: sections land in their rows, which keep their places; a writer sent back says so.
    await pass(32_300);
    expect(text(".rs-right .rs-hd")).toBe("Draft3 of 12 written");
    expect(document.querySelectorAll(".rs-sec.is-ready")).toHaveLength(3);
    expect(document.querySelectorAll(".rs-sec.is-back")).toHaveLength(2);
    expect(screen.getAllByText("sent back by code")).toHaveLength(2);
    expect(text('[data-sec="3"] .rs-bd')).toBe("built by code from the others, last");

    // The last read, then ready: the picture stays, with the report one click away.
    await pass(27_000);
    expect(screen.getByText("One more read of the whole draft")).toBeInTheDocument();
    expect(screen.getByText(/^claim check: \d+ of 34 parts · editor reading$/)).toBeInTheDocument();
    await pass(8000);
    const open = screen.getByRole("button", { name: "Open the report" });
    expect(open).toHaveFocus();
    expect(screen.getByRole("heading", { name: /^Ready/ })).toBeInTheDocument();
    expect(screen.getByText("49 of 50")).toBeInTheDocument();
    expect(screen.getAllByText("1 marked for staff").length).toBeGreaterThan(0);
    expect(document.querySelectorAll(".rs-sec.is-ready")).toHaveLength(12);
    expect(document.querySelectorAll(".rs-row")).toHaveLength(8);
    // What the owner took out: no line of what the check changed, no notice, no writers above the draft.
    expect(screen.queryByText(/taken out/)).toBeNull();
    expect(screen.queryByText(/notice/)).toBeNull();
    expect(screen.queryByText(/It does not mean the step is right/)).toBeNull();
    expect(document.querySelector(".pips, .pip")).toBeNull();
  });

  it("says a run that stopped stopped, as the server says why, and offers what was written and Settings", async () => {
    await start("?case=fail");
    await pass(62_000);
    const card = screen.getByRole("alert");
    expect(within(card).getByRole("heading", { name: /^Stopped/ })).toBeInTheDocument();
    expect(card).toHaveTextContent("This draft stopped making progress and was closed.");
    expect(card).toHaveTextContent("Sections 1, 2, 4, 5 and 6 were written and checked before the draft stopped");
    expect(card).toHaveTextContent("5 of 12 sections written");
    expect(within(card).getByRole("button", { name: "Try again" })).toBeInTheDocument();
    expect(within(card).getByRole("link", { name: "Settings" })).toHaveAttribute("href", "#/settings");
    expect(screen.getAllByText("not written")).toHaveLength(7);
    expect(screen.getByText("Stopped", { selector: ".rs-cap b" })).toBeInTheDocument();
    fireEvent.click(within(card).getByRole("button", { name: "Open what was written" }));
    await pass(500);
    expect(screen.getByRole("button", { name: "Back to the map" })).toBeInTheDocument();
  });

  it("marks a researcher that stopped while the others and the run go on", async () => {
    await start("?case=lost");
    await pass(30_000);
    const row = document.querySelector('[data-pin="row-Mississippi rules and code (2 of 2)"]')!;
    expect(row).toHaveClass("is-failed");
    expect(row).toHaveTextContent("stopped");
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("puts many researchers a topic a row, and says so", async () => {
    await start("?case=many");
    await pass(25_000);
    expect(screen.getByText("18 researchers")).toBeInTheDocument();
    expect(Array.from(document.querySelectorAll(".rs-nm")).map((n) => n.textContent)).toEqual([
      "Federal VR case requirements · 6 parts",
      "Mississippi rules and code · 6 parts",
      "Audit independence and the case review manual · 6 parts",
    ]);
  });

  it("says none refused when code refused none, rather than hiding it", async () => {
    await start("?case=clean");
    await pass(25_000);
    expect(screen.getByText("none refused by code")).toBeInTheDocument();
  });

  it("plays an older run honestly: what it does not say is left out, never shown as zero", async () => {
    await start("?case=old");
    await pass(2000);
    expect(screen.getByText("6 searches")).toBeInTheDocument();
    await pass(23_000);
    expect(screen.getByText("each one checked by code")).toBeInTheDocument();
    expect(screen.queryByText(/refused/)).toBeNull();
    expect(document.querySelectorAll(".rs-tile").length).toBeGreaterThan(0);
  });

  it("keeps the earlier stage behind ?legacy=1", async () => {
    await start("?legacy=1");
    await pass(20_000);
    expect(screen.getByRole("heading", { name: "Reading the library: 8 researchers at once" })).toBeInTheDocument();
    expect(document.querySelector(".run-show")).toBeNull();
  });
});

describe("the run screen under reduced motion", { timeout: 30_000 }, () => {
  beforeEach(() => {
    vi.useFakeTimers();
    window.matchMedia = ((q: string) => ({ matches: q.includes("reduce"), media: q, addEventListener() {}, removeEventListener() {} })) as unknown as typeof window.matchMedia;
  });
  afterEach(() => {
    vi.useRealTimers();
    delete (window as { matchMedia?: unknown }).matchMedia;
  });

  it("shows stills: the quote lit at once, nothing passing over it", async () => {
    await start();
    await pass(25_000);
    expect(document.querySelector(".run-show")).toHaveClass("is-still");
    expect(document.querySelector(".rs-q.is-pass")).toBeNull();
  });
});
