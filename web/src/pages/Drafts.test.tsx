// Drafts: every draft made, by procedure and then own requests, newest first, with a search; the row in focus can be
// archived, archived drafts come back with "Show archived" and can be unarchived; nothing is deleted.
import { forgetCache } from "../lib/cache";
import { act, fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { Client, Transport } from "../api/client";
import { SAMPLE_HISTORY } from "../api/samples";
import type { Procedures, RunSummary } from "../api/types";
import { byProcedure, dayHeading, matches, modeOfRun, startedWhen, versionName } from "../lib/drafts";
import { renderWith, sampleClient } from "../test/render";
import { Drafts } from "./Drafts";

const now = new Date(2026, 10, 28, 15, 0);
const at = (day: number, hour: number) => new Date(2026, 10, day, hour, 5).toISOString();
const WHEN = /((Today|Yesterday|[A-Z][a-z]{2}) \d{1,2}:\d{2} (am|pm)|[A-Z][a-z]{2} \d{1,2}, \d{4})/;

const row = (run_id: string, started: string, extra: Partial<RunSummary> = {}): RunSummary => ({
  run_id,
  request: `Request ${run_id}`,
  title: null,
  state: "ready",
  open_flags: 3,
  model: null,
  started,
  updated: started,
  ...extra,
});

const PROCEDURES: Procedures = {
  divisions: [
    { name: "Program Evaluation", procedures: [{ procedure_id: "pe-1", name: "Routine case review", request: "Draft a procedure for routine case reviews", described_in: "division draft", run: null }] },
    {
      name: "Internal Audit",
      procedures: [
        { procedure_id: "ia-1", name: "Satisfaction calls", request: "Draft a procedure for satisfaction calls", described_in: "division draft", run: null },
        { procedure_id: "ia-2", name: "Never drafted", request: "Draft a procedure for nothing yet", described_in: "division draft", run: null },
      ],
    },
  ],
};

describe("what each draft row says", () => {
  it("groups drafts by procedure in the board's order, newest first, then own requests", () => {
    const groups = byProcedure(
      [
        row("own-old", at(20, 9)),
        row("ia-new", at(27, 9), { procedure_id: "ia-1" }),
        row("pe-a", at(25, 9), { procedure_id: "pe-1" }),
        row("gone", at(26, 9), { procedure_id: "no-longer-listed" }),
        row("ia-old", at(21, 9), { procedure_id: "ia-1" }),
      ],
      PROCEDURES,
    );
    expect(groups.map((g) => [g.name, g.division, g.rows.map((r) => r.run_id).join(" ")])).toEqual([
      ["Routine case review", "Program Evaluation", "pe-a"],
      ["Satisfaction calls", "Internal Audit", "ia-new ia-old"],
      ["Own requests", "", "gone own-old"],
    ]);
    expect(byProcedure([row("x", at(20, 9), { procedure_id: "pe-1" })], null).map((g) => g.name)).toEqual(["Own requests"]);
  });

  it("names the mode the server recorded, older ids as today's, and nothing when none was recorded", () => {
    expect(modeOfRun({ mode: "expert" })).toBe("Expert");
    expect(modeOfRun({ mode: "quality" })).toBe("Expert");
    expect(modeOfRun({ mode: "balanced" })).toBe("Professional");
    // No guess from the model that wrote it.
    expect(modeOfRun({ ...row("a", at(28, 9), { model: "openrouter/anthropic/claude-haiku-5.5" }), mode: null })).toBe("");
    expect(modeOfRun({})).toBe("");
  });

  it("names a version by what it is and its date, with no number", () => {
    expect(versionName({ state: "finalized", finalized: "2026-11-28", started: at(20, 9) })).toBe("Finalized Nov 28, 2026");
    expect(versionName({ state: "ready", finalized: null, started: "2026-12-02T10:00:00+00:00" })).toBe("Draft Dec 2, 2026");
    expect(versionName({ state: "failed", started: "2026-11-19T10:00:00+00:00" })).toBe("Draft Nov 19, 2026");
  });

  it("says when a draft was started in a few words: the day and time this week, the date before", () => {
    expect(dayHeading(at(28, 9), now)).toBe("Today");
    expect(dayHeading(at(27, 23), now)).toBe("Yesterday");
    expect(dayHeading(at(24, 9), now)).toBe("Tuesday");
    expect(dayHeading(at(20, 9), now)).toBe("Nov 20, 2026");
    expect(startedWhen(at(28, 9), now)).toBe("Today 9:05 am");
    expect(startedWhen(at(24, 15), now)).toBe("Tue 3:05 pm");
    expect(startedWhen(at(20, 9), now)).toBe("Nov 20, 2026");
  });

  it("finds a draft by every word typed, in its title, procedure, division or mode", () => {
    expect(matches(["Routine case review", "Program Evaluation", "Expert"], "review expert")).toBe(true);
    expect(matches(["Routine case review", "Program Evaluation", "Expert"], "review audit")).toBe(false);
    expect(matches(["Routine case review"], "  ")).toBe(true);
  });
});

const group = (name: string) => screen.getByRole("columnheader", { name: new RegExp(`^${name}`) }).closest("tbody")!;
const rowOf = (text: string | RegExp) => screen.getAllByText(text)[0].closest("tr")!;

describe("the Drafts page", () => {
  it("lists drafts by procedure, then own requests, each with its status, start, mode and an Open button", async () => {
    renderWith(<Drafts />);
    const table = await screen.findByRole("table");
    expect(within(table.querySelector("thead")!).getAllByRole("columnheader").map((h) => h.textContent)).toEqual(["Draft", "Mode", "Status", "Started", "Actions"]);
    expect(within(table).getAllByRole("columnheader", { name: /./ }).slice(5).map((h) => h.textContent)).toEqual([
      "Routine case reviewCase reviews",
      "Annual risk assessmentOffice-wide",
      "Own requests",
    ]);
    const ready = within(group("Routine case review")).getByText("Routine Case Review of OVR and OVRB Cases").closest("tr")!;
    expect(ready.textContent).toMatch(new RegExp(`^Routine Case Review of OVR and OVRB CasesExpertDrafted · 21 open${WHEN.source}Open$`));
    expect(within(ready).getByRole("link", { name: /^Open Routine Case Review of OVR and OVRB Cases, / })).toHaveAttribute("href", "#/runs/sample-new-procedure");
    // The procedure's drafts, newest first: the newer draft, then the current version, which says so.
    const risk = within(group("Annual risk assessment")).getAllByRole("row").slice(1);
    expect(risk.map((r) => r.querySelector("td")!.textContent)).toEqual(["Annual Internal Audit Risk Assessment", "Annual Internal Audit Risk AssessmentCurrent version"]);
    expect(risk[1]).toHaveTextContent("Finalized Nov 20, 2026");
    expect(risk[0]).toHaveTextContent("Professional");
    // A run that predates modes and procedures is an own request, and its mode is read from the server, not guessed.
    const failed = within(group("Own requests")).getByText("Could not finish").closest("tr")!;
    expect(failed).toHaveTextContent("Draft a procedure for routine vocational rehabilitation case reviewsProfessionalCould not finish");
    expect(screen.getByText("4 drafts")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "New draft" })).toHaveAttribute("href", "#/");
  });

  it("offers Archive only on the row in focus, keeping the room so nothing moves", async () => {
    renderWith(<Drafts />);
    await screen.findByRole("table");
    expect(screen.queryByRole("button", { name: /^Archive / })).toBeNull();
    const open = screen.getByRole("link", { name: /^Open Routine Case Review of OVR and OVRB Cases, / });
    act(() => open.focus());
    const archive = screen.getByRole("button", { name: /^Archive Routine Case Review of OVR and OVRB Cases, Draft Nov 26, 2026$/ });
    expect(screen.getAllByRole("button", { name: /^Archive / })).toHaveLength(1);
    await userEvent.tab();
    expect(archive).toHaveFocus();
    await userEvent.tab();
    expect(screen.queryByRole("button", { name: /^Archive Routine Case Review/ })).toBeNull();
    // The pointer over a row offers it too.
    fireEvent.pointerEnter(rowOf("Draft a procedure for routine vocational rehabilitation case reviews"));
    expect(screen.getByRole("button", { name: /^Archive Draft a procedure for routine/ })).toBeInTheDocument();
  });

  it("archives a draft: it leaves the list, focus moves on, and Show archived brings it back quietly to unarchive", async () => {
    renderWith(<Drafts />);
    await screen.findByRole("table");
    act(() => screen.getByRole("link", { name: /^Open Routine Case Review of OVR and OVRB Cases, / }).focus());
    await userEvent.click(screen.getByRole("button", { name: /^Archive Routine Case Review/ }));
    await vi.waitFor(() => expect(screen.queryByText("Routine Case Review of OVR and OVRB Cases")).toBeNull());
    expect(screen.getByText("3 drafts")).toBeInTheDocument();
    expect(document.activeElement).toHaveAccessibleName(/^Open Annual Internal Audit Risk Assessment, /);
    const show = screen.getByRole("switch", { name: "Show archived" });
    expect(show).toHaveAttribute("aria-checked", "false");
    await userEvent.click(show);
    expect(show).toHaveAttribute("aria-checked", "true");
    await screen.findByText("Routine Case Review of OVR and OVRB Cases");
    expect(screen.getByText("3 drafts · 3 archived")).toBeInTheDocument();
    const archived = rowOf("Routine Case Review of OVR and OVRB Cases");
    expect(archived).toHaveClass("is-archived");
    expect(archived).toHaveTextContent("Archived");
    expect(rowOf("Test Procedure")).toHaveClass("is-archived");
    fireEvent.pointerEnter(archived);
    await userEvent.click(within(archived).getByRole("button", { name: /^Unarchive / }));
    await vi.waitFor(() => expect(rowOf("Routine Case Review of OVR and OVRB Cases")).not.toHaveClass("is-archived"));
    expect(screen.getByText("4 drafts · 2 archived")).toBeInTheDocument();
  });

  it("never offers to archive a procedure's current version or a draft still being written, and shows a refusal as sent", async () => {
    const refusing = sampleClient((inner): Transport => async (url, init) =>
      init.method === "PUT" ? new Response(JSON.stringify({ message: "This draft is still being written. It can be archived once it has finished or stopped." }), { status: 409 }) : inner(url, init),
    );
    renderWith(<Drafts />, refusing);
    await screen.findByRole("table");
    const current = within(group("Annual risk assessment")).getAllByRole("row")[2];
    fireEvent.pointerEnter(current);
    // The current version offers only the deliberate way out.
    expect(within(current).getAllByRole("button").map((b) => b.textContent)).toEqual(["Withdraw this version"]);
    const newer = within(group("Annual risk assessment")).getAllByRole("row")[1];
    fireEvent.pointerEnter(newer);
    await userEvent.click(within(newer).getByRole("button", { name: /^Archive / }));
    expect(await screen.findByRole("alert")).toHaveTextContent("This draft is still being written.");
    expect(within(newer).getByText("Annual Internal Audit Risk Assessment")).toBeInTheDocument();
  });

  it("filters as staff type, says how many of all are shown, and says when nothing matches", async () => {
    renderWith(<Drafts />);
    await screen.findByRole("table");
    const search = screen.getByRole("searchbox", { name: "Search drafts" });
    await userEvent.type(search, "OVRB");
    expect(screen.getAllByRole("link", { name: /^Open / })).toHaveLength(1);
    expect(screen.getByText("1 of 4")).toBeInTheDocument();
    await userEvent.clear(search);
    await userEvent.type(search, "office-wide");
    expect(screen.getAllByRole("link", { name: /^Open / })).toHaveLength(2);
    await userEvent.clear(search);
    await userEvent.type(search, "zzzz");
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.getByText("No draft matches “zzzz”.")).toBeInTheDocument();
  });

  it("says so when there are no drafts yet, and offers to try again when they could not be loaded", async () => {
    const none = { ...sampleClient(), listRuns: async () => [] } as unknown as Client;
    const { unmount } = renderWith(<Drafts />, none);
    expect(await screen.findByText("No drafts yet.")).toBeInTheDocument();
    unmount();
    forgetCache(); // another computer: nothing kept from the first
    let calls = 0;
    const failing = {
      ...sampleClient(),
      listRuns: async () => {
        calls += 1;
        throw new Error("The server did not answer.");
      },
    } as unknown as Client;
    renderWith(<Drafts />, failing);
    expect(await screen.findByText(/The drafts could not be loaded\. The server did not answer\./)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(calls).toBe(2);
  });

  it("asks for archived drafts only when Show archived is on", async () => {
    const asked: string[] = [];
    const client = sampleClient((inner): Transport => async (url, init) => {
      if (url.startsWith("/runs")) asked.push(url);
      return inner(url, init);
    });
    renderWith(<Drafts />, client);
    await screen.findByRole("table");
    await userEvent.click(screen.getByRole("switch", { name: "Show archived" }));
    await screen.findByText("Test Procedure");
    expect(asked).toEqual(["/runs", "/runs?archived=1"]);
    expect(SAMPLE_HISTORY.own).toBe("sample-own-test");
  });

  it("withdraws a current version from its row after a short confirmation; it leaves the list and comes back with Show archived", async () => {
    const bodies: unknown[] = [];
    const client = sampleClient((inner): Transport => async (url, init) => {
      if (init.method === "PUT") bodies.push(JSON.parse(String(init.body)));
      return inner(url, init);
    });
    renderWith(<Drafts />, client);
    await screen.findByRole("table");
    const current = within(group("Annual risk assessment")).getAllByRole("row")[2];
    fireEvent.pointerEnter(current);
    await userEvent.click(within(current).getByRole("button", { name: "Withdraw this version: Annual Internal Audit Risk Assessment, Finalized Nov 20, 2026" }));
    const confirm = screen.getByRole("group", { name: "Withdraw Annual Internal Audit Risk Assessment, Finalized Nov 20, 2026" });
    expect(confirm).toHaveTextContent("Withdraw this version? It is archived and leaves the board. The version finalized before it, if there is one, is current again. Nothing is deleted.");
    expect(within(confirm).getByRole("button", { name: "Withdraw" })).toHaveFocus();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("group", { name: /^Withdraw / })).toBeNull();
    expect(bodies).toHaveLength(0);
    fireEvent.pointerEnter(current);
    await userEvent.click(within(current).getByRole("button", { name: /^Withdraw this version/ }));
    await userEvent.click(screen.getByRole("button", { name: "Withdraw" }));
    await vi.waitFor(() => expect(bodies).toEqual([{ archived: true, withdraw_current: true }]));
    await vi.waitFor(() => expect(within(group("Annual risk assessment")).getAllByRole("row")).toHaveLength(2));
    await userEvent.click(screen.getByRole("switch", { name: "Show archived" }));
    const back = await screen.findByRole("link", { name: /^Open Annual Internal Audit Risk Assessment, Nov 18, 2026/ });
    expect(back.closest("tr")).toHaveTextContent("Archived");
  });
});
