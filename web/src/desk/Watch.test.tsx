// Watching a draft being made on the earlier stage (kept behind ?legacy=1): everything shown comes from the
// status, the document fills in place. The run screen that replaced it has its own tests (show/RunShow.test.tsx).
import { act, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, type Client } from "../api/client";
import type { RunStatus, RunView } from "../api/types";
import { renderWith, sampleClient, sampleDraft } from "../test/render";
import { loadSettings } from "../lib/modes";
import { RunDesk } from "./RunDesk";
import researching from "../../../tests/fixtures/status-researching.json";
import failed from "../../../tests/fixtures/status-failed.json";

const REQUEST = "Draft a procedure for routine vocational rehabilitation case reviews";

async function pass(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

function scripted(view: RunView, extra: Partial<Client> = {}) {
  const client = sampleClient();
  return {
    ...client,
    getRun: vi.fn(async () => JSON.parse(JSON.stringify(view))),
    getRunStatus: vi.fn(async () => ({ status: JSON.parse(JSON.stringify(view.status)), draft: null })),
    ...extra,
  } as Client;
}

beforeEach(() => window.history.replaceState(null, "", "/?legacy=1"));
afterEach(() => window.history.replaceState(null, "", "/"));

const counter = (words: string) => screen.getByText(words, { selector: "dt" }).nextElementSibling!.textContent;

describe("watching a draft being made", () => {
  afterEach(() => vi.useRealTimers());

  it("draws the run large while it is made, and waits on the stage with the report when it is ready", async () => {
    vi.useFakeTimers();
    const client = sampleClient();
    const { run_id } = await client.startRun({ request: REQUEST });
    renderWith(<RunDesk runId={run_id} />, client);
    await pass(0);
    expect(screen.getByText(`“${REQUEST}”`)).toBeInTheDocument();
    // The document is not shown while the run works; the run is.
    expect(document.getElementById("sec-1")).toBeNull();
    expect(screen.getByRole("button", { name: "Nothing written yet" })).toBeDisabled();

    await pass(12_000);
    expect(screen.getByText(/www.sos.ms.gov did not respond/)).toBeInTheDocument();

    await pass(8000);
    expect(screen.getByRole("heading", { name: "Reading the library: 8 researchers at once" })).toBeInTheDocument();
    expect(screen.getByText("usually about 1½ min")).toBeInTheDocument();
    expect(Number(counter("sections read"))).toBeGreaterThan(5);
    expect(Number(counter("quotes found"))).toBeGreaterThan(5);
    // Researchers grouped by topic, each on its own line with what it is doing; quotes found lit in their own words.
    expect(Array.from(document.querySelectorAll(".group-name")).map((n) => n.textContent)).toEqual([
      "Federal VR case requirements",
      "Mississippi rules and code",
      "Audit independence and the case review manual",
    ]);
    expect(document.querySelectorAll(".r")).toHaveLength(8);
    const lit = document.querySelector(".now.is-found");
    expect(lit?.querySelector("mark.lit")?.textContent).toMatch(/^“.+”$/);
    expect(lit?.querySelector(".now-cite")?.textContent).toBeTruthy();
    // Later stages wait as outlines.
    expect(document.querySelector(".sc-write")).toHaveClass("is-waiting");

    await pass(27_000);
    expect(screen.getByRole("heading", { name: "Writing the draft: 6 writers at once" })).toBeInTheDocument();
    expect(Array.from(document.querySelectorAll(".writer-name")).map((n) => n.textContent)).toEqual([
      "Sections 1, 2 and 6",
      "Sections 4 and 5",
      "Section 7",
      "Sections 8 and 9",
      "Sections 10 and 11",
      "Section 12",
    ]);
    expect(document.querySelector(".sc-read")).not.toHaveClass("is-focus");
    await pass(6000);
    expect(screen.getByText("Routine Case Review of OVR and OVRB Cases", { selector: ".stage-title" })).toBeInTheDocument();
    expect(document.querySelectorAll(".dcrow.is-ready")).toHaveLength(3);
    // A section that passed its check shows its title and first line.
    expect(screen.getByText(/Program area: Program Integrity/, { selector: ".dc-first" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Read what is written so far, 3 of 12" })).toBeEnabled();

    await pass(19_000);
    expect(Number(counter("not found"))).toBe(1);

    await pass(16_000);
    // Ready: the screen stays, with the report one click away. Nothing changes screen by itself.
    expect(screen.getByRole("heading", { name: "The draft is ready" })).toBeInTheDocument();
    expect(screen.getByText(/^Made in 1 min 2\d s for 7¢: 6 searches, 8 researchers, 6 writers, 50 quotes checked$/)).toBeInTheDocument();
    // The mode and the models used, in a few words, once on the screen, and nothing on where they ran.
    expect(document.querySelector(".stage-meta")).toHaveTextContent(/^Routine Case Review of OVR and OVRB CasesStarted \d+:\d\d [ap]m · Professional · Model: Haiku 5\.5$/);
    expect(screen.getAllByText(/Model: Haiku 5\.5/)).toHaveLength(1);
    expect(document.body).not.toHaveTextContent(/OpenRouter|outside models|AWS/i);
    const card = screen.getByRole("region", { name: "Routine Case Review of OVR and OVRB Cases" });
    expect(card).toHaveTextContent("49 of 50 quotes found word for word");
    expect(card).toHaveTextContent("1 quote needs review");
    expect(within(card).getByRole("link", { name: "Replay" })).toHaveAttribute("href", `#/runs/${run_id}/replay`);
    expect(screen.getByText("start to finish")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Before you rely on it" })).toBeNull();
    const open = within(card).getByRole("button", { name: "Open the report" });
    expect(open).toHaveFocus();
    vi.useRealTimers();
    await userEvent.click(open);
    // The report, quotes beside, with its summary at the head.
    expect(await screen.findByRole("group", { name: "Before you rely on it" })).toBeInTheDocument();
    // The made-in line in the report leads back to the finished stage.
    expect(screen.getByRole("link", { name: /^Made in 1 min 2\d s for 7¢: .+Show the run drawn\.$/ })).toHaveAttribute("href", `#/runs/${run_id}/made`);
    // In the report the label sits beside the made-in line, and nowhere else.
    expect(screen.getByText("Professional · Model: Haiku 5.5", { selector: ".story-made" })).toBeInTheDocument();
    expect(screen.getAllByText(/Model: Haiku 5\.5/)).toHaveLength(1);
    expect(screen.queryByRole("button", { name: "Details" })).toBeNull();
    expect(document.body).not.toHaveTextContent(/OpenRouter|outside models|AWS|Quality mode/i);
  });

  it("reads what is written so far, opens a quote's source, and goes back to the map", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const client = sampleClient();
    const { run_id } = await client.startRun({ request: REQUEST });
    renderWith(<RunDesk runId={run_id} />, client);
    await pass(72_000);
    await userEvent.click(screen.getByRole("button", { name: /^Read what is written so far, \d+ of 12$/ }));
    expect(screen.getByText(/Read only until it is ready/)).toBeInTheDocument();
    await userEvent.click(within(document.getElementById("block-7.7")!).getByRole("button", { name: /34 CFR 361.47\(a\)\(9\)/ }));
    expect(await screen.findByRole("heading", { name: "Record of services" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Back to the run" }));
    await userEvent.click(screen.getByRole("button", { name: "Back to the map" }));
    expect(screen.getByRole("heading", { name: /Writing the draft|Checking every quote/ })).toBeInTheDocument();
    expect(document.getElementById("block-7.7")).toBeNull();
  });

  it("shows what an older run can say, and hides what it cannot know", async () => {
    vi.useFakeTimers();
    const status = { ...(researching as RunStatus), started: new Date().toISOString() };
    renderWith(<RunDesk runId="old" />, scripted({ status, draft: null }));
    await pass(0);
    expect(Array.from(document.querySelectorAll(".group-name")).map((n) => n.textContent)).toEqual([
      "Federal VR case requirements (34 CFR 361)",
      "Mississippi rules and code",
      "Audit independence and the case review manual",
    ]);
    expect(Array.from(document.querySelectorAll(".r .now")).map((n) => n.textContent)).toEqual(["Finished", "Reading Title 32, Part 21.", "Waiting to start"]);
    // An older run says nothing of writers: none are drawn.
    expect(document.querySelectorAll(".writer, .writers-small li")).toHaveLength(0);
    expect(screen.getByText("www.sos.ms.gov did not respond. TraceBright used the copy saved on November 26, 2026.")).toBeInTheDocument();
    expect(counter("sections read")).toBe("20");
    expect(screen.queryByText(/usually about/)).toBeNull();
    expect(screen.getByText("Nothing has happened yet.")).toBeInTheDocument();
  });

  it("counts the quotes already checked in delivered sections when the status has not counted them yet", async () => {
    vi.useFakeTimers();
    const draft = sampleDraft();
    const partial = { ...draft, sections: draft.sections.filter((s) => s.number === 7), flags: [] };
    const status = { ...(researching as RunStatus), state: "writing" as const, sections_ready: [7], citations_checked: 0, citations_verified: 0, started: new Date().toISOString() };
    renderWith(<RunDesk runId="partial" />, scripted({ status, draft: partial }));
    await pass(0);
    expect(counter("quotes checked")).toBe("26");
    expect(counter("not found")).toBe("1");
    expect(document.querySelectorAll(".dcrow.is-ready")).toHaveLength(1);
    await act(async () => {
      screen.getByRole("button", { name: "Read what is written so far, 1 of 12" }).click();
    });
    expect(document.getElementById("block-7.6")).toBeInTheDocument();
    expect(document.getElementById("sec-1")).toHaveClass("is-ghost");
  });

  it("prefers the status's own count of checked quotes once it keeps one", async () => {
    vi.useFakeTimers();
    const draft = sampleDraft();
    const partial = { ...draft, sections: draft.sections.filter((s) => s.number === 7), flags: [] };
    const status = { ...(researching as RunStatus), state: "writing" as const, sections_ready: [7, 3], citations_checked: 49, citations_verified: 48, started: new Date().toISOString() };
    renderWith(<RunDesk runId="partial" />, scripted({ status, draft: partial }));
    await pass(0);
    expect(counter("quotes checked")).toBe("49");
    expect(counter("not found")).toBe("1");
  });

  it("says so plainly when nothing has changed for a while", async () => {
    vi.useFakeTimers();
    const status = { ...(researching as RunStatus), started: new Date().toISOString() };
    renderWith(<RunDesk runId="quiet" />, scripted({ status, draft: null }));
    await pass(0);
    expect(screen.queryByText(/Nothing has changed for/)).toBeNull();
    await pass(36_000);
    expect(screen.getByText("Still reading. Nothing has changed for 35 s.")).toBeInTheDocument();
  });

  it("words the wait from how long drafts usually take, and says when this one is longer", async () => {
    vi.useFakeTimers();
    const status = { ...(researching as RunStatus), typical_seconds: 100, started: new Date(Date.now() - 4 * 60_000).toISOString() };
    renderWith(<RunDesk runId="slow" />, scripted({ status, draft: null }));
    await pass(0);
    expect(screen.getByText("longer than usual")).toBeInTheDocument();
  });
});

describe("a run that did not finish", () => {
  it("gives the reason, what was saved and what to do, and can start again", async () => {
    const startRun = vi.fn(async () => ({ run_id: "again-1" }));
    renderWith(<RunDesk runId="sample-earlier-attempt" />, scripted({ status: failed as RunStatus, draft: null }, { startRun }));
    expect(await screen.findByText("TraceBright could not finish this draft.")).toBeInTheDocument();
    expect(screen.getByText(/stopped making progress and was closed/)).toBeInTheDocument();
    expect(screen.getByText(/28 sections read, 19 findings/)).toBeInTheDocument();
    expect(screen.getByText("until it stopped")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Nothing written yet" })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    // The same request, on the models in force now: a draft made before modes takes the default mode.
    expect(startRun).toHaveBeenCalledWith({ request: failed.request });
    expect(window.location.hash).toBe("#/runs/again-1");
  });

  it("gives the server's short reason when the credit has run out, with Try again and a plain link to Settings", async () => {
    // The deployment offers a choice of models, as the page heard when it opened.
    await loadSettings(sampleClient());
    const startRun = vi.fn(async () => ({ run_id: "again-2" }));
    const status = {
      ...(failed as RunStatus),
      mode: "expert",
      error: { code: "out_of_credit", message: "OpenRouter credit has run out. Switch models in Settings.", saved: null, next_step: null },
    } as RunStatus;
    renderWith(<RunDesk runId="sample-earlier-attempt" />, scripted({ status, draft: null }, { startRun }));
    const card = await screen.findByRole("alert");
    expect(card).toHaveTextContent("TraceBright could not finish this draft.OpenRouter credit has run out. Switch models in Settings.");
    expect(within(card).queryByText("What was saved")).toBeNull();
    expect(within(card).getByRole("link", { name: "Settings" })).toHaveAttribute("href", "#/settings");
    await userEvent.click(within(card).getByRole("button", { name: "Try again" }));
    expect(startRun).toHaveBeenCalledWith({ request: failed.request, mode: "expert" });
  });

  it("says plainly when a draft cannot be opened", async () => {
    const getRun = vi.fn(async () => {
      throw new ApiError(404, "This draft was not found. It may have been removed.");
    });
    renderWith(<RunDesk runId="gone" />, { ...sampleClient(), getRun } as Client);
    expect(await screen.findByRole("heading", { name: "This draft could not be opened" })).toBeInTheDocument();
    expect(screen.getByText("This draft was not found. It may have been removed.")).toBeInTheDocument();
    expect(screen.getByText("Every draft is listed on the Drafts page.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Go to Drafts" })).toHaveAttribute("href", "#/drafts");
  });
});
