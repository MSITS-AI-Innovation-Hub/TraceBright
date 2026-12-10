import { forgetCache } from "../lib/cache";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { Transport } from "../api/client";
import { allCommands } from "../lib/commands";
import { renderWith, sampleClient } from "../test/render";
import { Procedures } from "../pages/Procedures";
import { AskDesk, cardDate } from "./AskDesk";

function recordingClient() {
  const bodies: Record<string, unknown>[] = [];
  const client = sampleClient((inner): Transport => async (url, init) => {
    if (init.method === "POST") bodies.push(JSON.parse(String(init.body)));
    return inner(url, init);
  });
  return { client, bodies };
}

const box = () => screen.getByLabelText("What procedure do you need?");
const draftButton = () => screen.getByRole("button", { name: /^(Draft|Starting…)$/ });

async function openModes() {
  await userEvent.click(await screen.findByRole("button", { name: /^Mode: / }));
  return screen.getByRole("menu", { name: "Mode" });
}

describe("the home page", () => {
  it("shows the question with the mark before it, the request box with its controls inside, and the recent drafts; nothing else", async () => {
    renderWith(<AskDesk />);
    const h1 = screen.getByRole("heading", { level: 1 });
    expect(h1).toHaveTextContent(/^What procedure do you need\?$/);
    expect(h1.firstElementChild).toHaveClass("composer-mark");
    expect(h1.firstElementChild).toHaveAttribute("aria-hidden", "true");
    const ask = box().closest(".ask-box") as HTMLElement;
    expect(within(ask).getByRole("button", { name: "Add notes or an older draft" })).toBeInTheDocument();
    expect(await within(ask).findByRole("button", { name: "Mode: Professional" })).toHaveTextContent(/^Professional$/);
    expect(within(ask).getByRole("button", { name: "Draft" })).toBeInTheDocument();
    await screen.findByRole("region", { name: "Recent drafts" });
    // The procedures have their own page; no side panels, no examples, no explanatory sentences.
    expect(screen.queryByRole("region", { name: "MDRS procedures" })).toBeNull();
    expect(screen.queryByRole("complementary")).toBeNull();
    expect(screen.queryByRole("list", { name: "Examples" })).toBeNull();
    expect(document.body).not.toHaveTextContent(/checked word for word|Check before a demo|Public or synthetic/);
  });

  it("shows the three newest drafts as cards, each with its title, a status tag and its date, and View all", async () => {
    renderWith(<AskDesk />);
    const recent = await screen.findByRole("region", { name: "Recent drafts" });
    const cards = within(recent).getAllByRole("listitem");
    expect(cards).toHaveLength(3);
    const links = cards.map((c) => within(c).getByRole("link"));
    expect(links[0]).toHaveAttribute("href", "#/runs/sample-new-procedure");
    expect(links[0]).toHaveTextContent(/^Routine Case Review of OVR and OVRB CasesDrafted · 21 openNov 26$/);
    expect(links[1]).toHaveTextContent("Could not finish");
    expect(within(recent).getByRole("link", { name: "View all" })).toHaveAttribute("href", "#/drafts");
    // A preview stands for the page; only a draft code has checked has a stretch lit.
    expect(links[0].querySelector(".hc-pv b")).not.toBeNull();
    expect(links[1].querySelector(".hc-pv b")).toBeNull();
  });

  it("shows no cards and no empty box when there are no drafts yet", async () => {
    const none = { ...sampleClient(), listRuns: async () => [] };
    renderWith(<AskDesk />, none as unknown as ReturnType<typeof sampleClient>);
    await vi.waitFor(() => expect(document.querySelector(".home.is-waiting")).toBeNull());
    expect(screen.queryByRole("region", { name: "Recent drafts" })).toBeNull();
    expect(document.querySelector(".home-recent")).toBeNull();
  });

  it("dates a card by its day this year, and with the year before it", () => {
    const now = new Date(2026, 10, 28);
    expect(cardDate("2026-11-26T15:00:00", now)).toBe("Nov 26");
    expect(cardDate("2025-12-02T15:00:00", now)).toBe("Dec 2, 2025");
  });

  it("names the mode when closed and, opened, gives each mode's cost and its one use from the server", async () => {
    renderWith(<AskDesk />);
    const menu = await openModes();
    const items = within(menu).getAllByRole("menuitemradio");
    expect(items.map((i) => [i.getAttribute("aria-label"), i.getAttribute("aria-checked")])).toEqual([
      ["Professional", "true"],
      ["Expert", "false"],
    ]);
    expect(items[0]).toHaveAccessibleDescription("7¢ · Everyday use");
    expect(items[1]).toHaveAccessibleDescription("53¢ · Complex procedures");
    // No time, sentence or "about"; and no separate model picker.
    expect(menu).toHaveTextContent(/^ModeProfessional7¢ · Everyday useExpert53¢ · Complex procedures$/);
    expect(screen.queryByRole("button", { name: /^Model: / })).toBeNull();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("menu")).toBeNull();
    expect(screen.getByRole("button", { name: "Mode: Professional" })).toHaveFocus();
  });

  it("gives the AWS models' modes when they are switched on, and the use alone when a cost is not known", async () => {
    const { client } = recordingClient();
    await client.setOutsideModels(false);
    const unmeasured = {
      ...client,
      getModes: async () => {
        const all = await client.getModes();
        return { ...all, modes: all.modes.map((m) => (m.id === "expert" ? { ...m, about_cost_usd: null } : m)) };
      },
    };
    renderWith(<AskDesk />, unmeasured as typeof client);
    const items = within(await openModes()).getAllByRole("menuitemradio");
    expect(items.map((i) => i.textContent)).toEqual(["Professional74¢ · Everyday use", "ExpertComplex procedures"]);
  });

  it("sends the mode chosen with the request, remembers it, and the Procedures page's one click uses it too", async () => {
    const { client, bodies } = recordingClient();
    const { unmount } = renderWith(<AskDesk />, client);
    await userEvent.click(within(await openModes()).getByRole("menuitemradio", { name: "Expert" }));
    expect(screen.getByRole("button", { name: "Mode: Expert" })).toHaveFocus();
    expect(localStorage.getItem("tracebright.mode")).toBe("expert");
    await userEvent.type(box(), "Draft a DDS procedure{Enter}");
    await screen.findByRole("button", { name: "Starting…" });
    expect(bodies[0]).toMatchObject({ request: "Draft a DDS procedure", mode: "expert" });
    unmount();
    renderWith(<Procedures />, client);
    expect(await screen.findByRole("button", { name: "Mode: Expert" })).toHaveTextContent(/^ModeExpert$/);
    await userEvent.click(await screen.findByRole("button", { name: "Draft Vendor payment review" }));
    await waitFor(() => expect(bodies[1]).toMatchObject({ request: "Draft a procedure for reviewing payments to vendors", mode: "expert", procedure_id: "vendor-payments" }));
    // The board shows it drafting at once, before it is asked again.
    expect(await screen.findByRole("link", { name: "Open the draft of Vendor payment review" })).toBeInTheDocument();
  });

  it("starts in the mode chosen last on this computer, reading an older id as today's mode", async () => {
    for (const [saved, chosen] of [
      ["expert", "Expert"],
      ["quality", "Expert"],
      ["low_cost", "Professional"],
      ["something-else", "Professional"],
    ]) {
      localStorage.setItem("tracebright.mode", saved);
      const { unmount } = renderWith(<AskDesk />);
      expect(await screen.findByRole("button", { name: `Mode: ${chosen}` })).toBeInTheDocument();
      unmount();
    }
  });

  it("shows no menu when the server offers one mode, and drafts in it", async () => {
    const { client, bodies } = recordingClient();
    const one = {
      ...client,
      getModes: async () => {
        const all = await client.getModes();
        return { ...all, modes: all.modes.filter((m) => m.id === "expert") };
      },
    };
    renderWith(<AskDesk />, one as typeof client);
    await screen.findByRole("region", { name: "Recent drafts" });
    await new Promise((r) => setTimeout(r, 50));
    expect(screen.queryByRole("button", { name: /^Mode: / })).toBeNull();
    expect(screen.queryByRole("button", { name: /^Model: / })).toBeNull();
    await userEvent.type(box(), "Draft a DDS procedure");
    await userEvent.click(draftButton());
    await screen.findByRole("button", { name: "Starting…" });
    expect(bodies[0]).toMatchObject({ request: "Draft a DDS procedure", mode: "expert" });
  });

  it("offers the models in the same place for a server that has no modes", async () => {
    const { client, bodies } = recordingClient();
    const older = { ...client, getModes: async () => Promise.reject(new Error("TraceBright does not know that address.")) };
    renderWith(<AskDesk />, older as typeof client);
    await userEvent.click(await screen.findByRole("button", { name: "Model: Claude Sonnet 4.6" }));
    await userEvent.click(screen.getByRole("menuitemradio", { name: "Claude Haiku 4.5" }));
    await userEvent.type(box(), "Draft a DDS procedure");
    await userEvent.click(draftButton());
    await screen.findByRole("button", { name: "Starting…" });
    expect(bodies[0]).toMatchObject({ request: "Draft a DDS procedure", model: "us.anthropic.claude-haiku-4-5-20251001-v1:0" });
    expect(bodies[0]).not.toHaveProperty("mode");
  });

  it("offers the latest finished draft in the command menu", async () => {
    renderWith(<AskDesk />);
    await vi.waitFor(() => expect(allCommands().some((c) => c.label === "Open the latest draft")).toBe(true));
    allCommands()
      .find((c) => c.label === "Open the latest draft")!
      .run();
    expect(window.location.hash).toBe("#/runs/sample-new-procedure");
  });

  it("says what to do when asked to draft nothing, and sends nothing", async () => {
    const { client, bodies } = recordingClient();
    renderWith(<AskDesk />, client);
    expect(draftButton()).toHaveClass("is-idle");
    await userEvent.type(box(), "   ");
    await userEvent.click(draftButton());
    expect(screen.getByRole("alert")).toHaveTextContent("Type the procedure you need first.");
    expect(box()).toHaveAccessibleDescription("Type the procedure you need first.");
    expect(bodies).toHaveLength(0);
  });

  it("drafts on Enter, and keeps Shift+Enter for a new line", async () => {
    const { client, bodies } = recordingClient();
    renderWith(<AskDesk />, client);
    await userEvent.type(box(), "Draft a procedure{Shift>}{Enter}{/Shift}for calls");
    expect(bodies).toHaveLength(0);
    expect(draftButton()).not.toHaveClass("is-idle");
    await userEvent.type(box(), "{Enter}");
    await screen.findByRole("button", { name: "Starting…" });
    expect(bodies[0]).toMatchObject({ request: "Draft a procedure\nfor calls" });
  });

  it("adds notes from the + menu inside the box, sends them, and sends none once they are removed", async () => {
    const { client, bodies } = recordingClient();
    renderWith(<AskDesk />, client);
    const add = screen.getByRole("button", { name: "Add notes or an older draft" });
    await userEvent.click(add);
    const menu = screen.getByRole("menu", { name: "Add" });
    expect(menu).toHaveAccessibleDescription("Public or synthetic data only");
    expect(within(menu).getAllByRole("menuitem").map((i) => i.getAttribute("aria-label"))).toEqual(["Notes", "Older draft"]);
    await userEvent.click(within(menu).getByRole("menuitem", { name: "Notes" }));
    const notes = screen.getByLabelText("Notes");
    expect(notes).toHaveFocus();
    await userEvent.type(notes, "Two reviewers per district.");
    await userEvent.type(box(), "Draft a procedure{Enter}");
    await screen.findByRole("button", { name: "Starting…" });
    expect(bodies[0]).toMatchObject({ request: "Draft a procedure", notes: "Two reviewers per district." });
  });

  it("forgets notes that were removed", async () => {
    const { client, bodies } = recordingClient();
    renderWith(<AskDesk />, client);
    await userEvent.click(screen.getByRole("button", { name: "Add notes or an older draft" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Notes" }));
    await userEvent.type(screen.getByLabelText("Notes"), "Gone soon");
    await userEvent.click(screen.getByRole("button", { name: "Remove the notes" }));
    expect(screen.queryByLabelText("Notes")).toBeNull();
    expect(box()).toHaveFocus();
    await userEvent.type(box(), "Draft a procedure{Enter}");
    await screen.findByRole("button", { name: "Starting…" });
    expect(bodies[0]).not.toHaveProperty("notes");
  });

  it("attaches an older draft, shows its name and size in the box, and sends it", async () => {
    const { client, bodies } = recordingClient();
    renderWith(<AskDesk />, client);
    const file = new File(["older words"], "case-review-2019.txt", { type: "text/plain" });
    fireEvent.change(screen.getByLabelText(/Older draft/), { target: { files: [file] } });
    expect(screen.getByText("case-review-2019.txt")).toBeInTheDocument();
    expect(screen.getByText("1 KB")).toBeInTheDocument();
    await userEvent.type(box(), "Draft a procedure{Enter}");
    await screen.findByRole("button", { name: "Starting…" });
    expect(bodies[0]).toMatchObject({ attachment_name: "case-review-2019.txt" });
  });

  it("refuses a .docx over 5 MB with a message", async () => {
    renderWith(<AskDesk />);
    const big = new File(["x"], "older.docx");
    Object.defineProperty(big, "size", { value: 6 * 1024 * 1024 });
    fireEvent.change(screen.getByLabelText(/Older draft/), { target: { files: [big] } });
    expect(screen.getAllByRole("alert").some((a) => /larger than 5 MB/.test(a.textContent ?? ""))).toBe(true);
    expect(screen.queryByText("older.docx")).toBeNull();
  });

  it("opens the run at once after starting it", async () => {
    renderWith(<AskDesk />);
    await userEvent.type(box(), "Draft a procedure");
    await userEvent.click(draftButton());
    await vi.waitFor(() => expect(window.location.hash).toMatch(/^#\/runs\/sample-run-1$/));
  });

  it("shows the reason when the server refuses to start", async () => {
    const client = sampleClient((inner): Transport => async (url, init) =>
      init.method === "POST" ? new Response(JSON.stringify({ message: "That model is not answering on this account right now. Pick another model." }), { status: 400 }) : inner(url, init),
    );
    renderWith(<AskDesk />, client);
    await userEvent.type(box(), "Draft it");
    await userEvent.click(draftButton());
    expect(await screen.findByText(/Pick another model/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Draft" })).toBeEnabled();
  });
});

describe("the procedures, on their own page", () => {
  it("shows every procedure by division, each with a status tag and one button, a quiet count, and the mode its Draft uses", async () => {
    renderWith(<Procedures />);
    const board = await screen.findByRole("region", { name: "MDRS procedures" });
    expect(within(board).getByRole("heading", { level: 1 })).toHaveTextContent("MDRS procedures");
    expect(await within(board).findByRole("button", { name: "Mode: Professional" })).toHaveTextContent(/^ModeProfessional$/);
    expect(within(board).getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual(["Case reviews", "Financial reviews", "Decision quality", "Monitoring", "Office-wide"]);
    expect(within(board).getAllByRole("listitem")).toHaveLength(17);
    expect(board).toHaveTextContent("1 of 17 finalized · 1 drafted");
    const drafted = within(board).getByText("Routine case review").closest("li")!;
    expect(drafted).toHaveTextContent("Routine case reviewHistoryDrafted · 21 openOpen");
    expect(within(drafted).getByRole("link", { name: "Open the draft of Routine case review" })).toHaveAttribute("href", "#/runs/sample-new-procedure");
    const fresh = within(board).getByText("Vendor payment review").closest("li")!;
    expect(fresh).toHaveTextContent("Vendor payment reviewNot startedDraft");
    expect(within(fresh).getAllByRole("button")).toHaveLength(1);
    // No line under the names.
    expect(board).not.toHaveTextContent(/From the/);
  });

  it("starts a procedure's draft in one click, sending its request and id", async () => {
    const { client, bodies } = recordingClient();
    renderWith(<Procedures />, client);
    await userEvent.click(await screen.findByRole("button", { name: "Draft Vendor payment review" }));
    await vi.waitFor(() => expect(window.location.hash).toMatch(/^#\/runs\/sample-run-1$/));
    expect(bodies[0]).toMatchObject({ request: "Draft a procedure for reviewing payments to vendors", procedure_id: "vendor-payments" });
  });

  it("says so in plain words when the server has no procedures, and offers to try again when they could not be loaded", async () => {
    const empty = sampleClient((inner): Transport => async (url, init) => (url.endsWith("/procedures") ? new Response(JSON.stringify({ divisions: [] }), { status: 200 }) : inner(url, init)));
    const { unmount } = renderWith(<Procedures />, empty);
    expect(await screen.findByText(/No procedures are listed on this server/)).toBeInTheDocument();
    unmount();
    forgetCache(); // another computer: nothing kept from the first
    const failing = sampleClient((inner): Transport => async (url, init) => (url.endsWith("/procedures") ? new Response("{}", { status: 404 }) : inner(url, init)));
    renderWith(<Procedures />, failing);
    expect(await screen.findByText(/The procedures could not be loaded/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("tags each state: drafting, drafted with open items, finalized on the server's UTC date, could not finish", async () => {
    const { Board } = await import("./Board");
    const run = (state: "researching" | "ready" | "finalized" | "failed", extra = {}) => ({ run_id: `r-${state}`, state, title: "T", open_flags: 2, updated: "2026-11-28T01:30:00+00:00", finalized: null, ...extra });
    const proc = (name: string, r: ReturnType<typeof run>) => ({ procedure_id: name, name, request: name, described_in: "division draft" as const, run: r });
    renderWith(
      <Board
        busy={null}
        loading={false}
        onStart={() => {}}
        data={{
          divisions: [
            {
              name: "Office-wide",
              procedures: [
                proc("Annual risk assessment", run("finalized", { finalized: "2026-11-28" })),
                proc("Records retention check", run("researching")),
                proc("Data access review", run("ready")),
                proc("Purchase card review", run("failed")),
              ],
            },
          ],
        }}
      />,
    );
    const row = (name: string) => screen.getByText(name).closest("li")!;
    expect(row("Annual risk assessment")).toHaveTextContent("Finalized Nov 28, 2026Open");
    expect(row("Records retention check")).toHaveTextContent("DraftingOpen");
    expect(row("Data access review")).toHaveTextContent("Drafted · 2 openOpen");
    expect(row("Purchase card review")).toHaveTextContent("Could not finishDraft");
    expect(within(row("Purchase card review")).getByText("Could not finish")).toHaveClass("is-stop");
    expect(screen.getByRole("region", { name: "MDRS procedures" })).toHaveTextContent("1 of 4 finalized · 1 drafted · 1 drafting");
  });
});

describe("a procedure's versions", () => {
  const riskRow = async () => (await screen.findByText("Annual risk assessment")).closest("li")!;

  it("chooses in sample mode as the server does: finalized last is current, a newer unfinished draft beside it", async () => {
    const { chooseRuns } = await import("../api/samples");
    const r = (run_id: string, state: "finalized" | "ready" | "failed" | "writing", started: string, updated = started, archived = false) => ({ run_id, request: "", title: null, state, open_flags: 0, model: null, started, updated, archived });
    const final = r("a", "finalized", "2026-11-18", "2026-11-27");
    const newer = r("b", "finalized", "2026-11-20", "2026-11-21");
    const writing = r("c", "writing", "2026-11-25");
    expect(chooseRuns([newer, final, writing])).toEqual({ current: final, draft: writing, shown: final });
    expect(chooseRuns([r("d", "failed", "2026-11-26"), r("e", "ready", "2026-11-20")]).shown?.run_id).toBe("e");
    expect(chooseRuns([r("f", "ready", "2026-11-20", "2026-11-20", true)])).toEqual({ current: null, draft: null, shown: null });
    // The server refuses to archive the current version, in plain words.
    const client = sampleClient();
    await expect(client.archiveRun("sample-risk-finalized", true)).rejects.toThrow("This is the current version of Annual risk assessment, so it stays on the board.");
  });

  it("keeps the finalized current version on its row, with a newer draft under it and its own Open", async () => {
    renderWith(<Procedures />);
    const row = await riskRow();
    expect(row).toHaveTextContent("Annual risk assessmentHistoryFinalized Nov 20, 2026OpenDrafted · 21 openOpen draft");
    expect(within(row).getByRole("link", { name: "Open the current version of Annual risk assessment" })).toHaveAttribute("href", "#/runs/sample-risk-finalized");
    expect(within(row).getByRole("link", { name: "Open the newer draft of Annual risk assessment" })).toHaveAttribute("href", "#/runs/sample-risk-redraft");
    // While a newer draft exists, a second one is not offered from the board.
    expect(within(row).queryByRole("button", { name: /Draft/ })).toBeNull();
  });

  it("offers Draft new version on a finalized procedure with no newer draft, in the mode chosen", async () => {
    const { client, bodies } = recordingClient();
    const finalizedOnly = {
      ...client,
      getProcedures: async () => {
        const all = await client.getProcedures();
        for (const p of all.divisions.flatMap((d) => d.procedures)) if (p.procedure_id === "risk-assessment") p.draft = null;
        return all;
      },
    };
    renderWith(<Procedures />, finalizedOnly as typeof client);
    const row = await riskRow();
    expect(row).toHaveTextContent("Annual risk assessmentHistoryFinalized Nov 20, 2026OpenDraft new version");
    await userEvent.click(within(await openModes()).getByRole("menuitemradio", { name: "Expert" }));
    await userEvent.click(within(row).getByRole("button", { name: "Draft a new version of Annual risk assessment" }));
    await vi.waitFor(() => expect(window.location.hash).toMatch(/^#\/runs\/sample-run-1$/));
    expect(bodies[0]).toMatchObject({ request: "Draft a procedure for the annual internal audit risk assessment", procedure_id: "risk-assessment", mode: "expert" });
  });

  it("opens a quiet history of every draft, newest first, named by what it is and its date, and closes with Escape", async () => {
    renderWith(<Procedures />);
    const row = await riskRow();
    const button = within(row).getByRole("button", { name: "History of Annual risk assessment" });
    expect(button).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(button);
    expect(button).toHaveAttribute("aria-expanded", "true");
    const list = await within(row).findByRole("region", { name: "History of Annual risk assessment" });
    const items = await within(list).findAllByRole("listitem");
    expect(items.map((i) => i.textContent)).toEqual([
      "Draft Nov 24, 2026Drafted · 21 openProfessionalOpen",
      "Finalized Nov 20, 2026Withdraw this versionCurrent versionExpertOpen",
      "Draft Nov 17, 2026ArchivedProfessionalOpen",
    ]);
    expect(within(items[1]).getByRole("link", { name: "Open Finalized Nov 20, 2026, the current version" })).toHaveAttribute("href", "#/runs/sample-risk-finalized");
    expect(items[2]).toHaveClass("is-archived");
    within(items[0]).getByRole("link").focus();
    await userEvent.keyboard("{Escape}");
    expect(within(row).queryByRole("region")).toBeNull();
    expect(button).toHaveFocus();
    // Only one history is open at a time, and a procedure never drafted has none.
    const fresh = within(await screen.findByRole("region", { name: "MDRS procedures" })).getByText("Vendor payment review").closest("li")!;
    expect(within(fresh).queryByRole("button", { name: /^History/ })).toBeNull();
  });

  it("withdraws the current version from its history after a short confirmation, and the board shows what is left", async () => {
    const bodies: unknown[] = [];
    const client = sampleClient((inner): Transport => async (url, init) => {
      if (init.method === "PUT") bodies.push(JSON.parse(String(init.body)));
      return inner(url, init);
    });
    renderWith(<Procedures />, client);
    const row = await riskRow();
    await userEvent.click(within(row).getByRole("button", { name: "History of Annual risk assessment" }));
    const list = await within(row).findByRole("region", { name: "History of Annual risk assessment" });
    const withdraw = await within(list).findByRole("button", { name: "Withdraw this version: Annual risk assessment, Finalized Nov 20, 2026" });
    await userEvent.click(withdraw);
    const confirm = within(list).getByRole("group", { name: "Withdraw Annual risk assessment, Finalized Nov 20, 2026" });
    expect(confirm).toHaveTextContent("Withdraw this version? It is archived and leaves the board.");
    // Keep it changes nothing.
    await userEvent.click(within(confirm).getByRole("button", { name: "Keep it" }));
    expect(bodies).toHaveLength(0);
    await userEvent.click(withdraw);
    await userEvent.click(within(list).getByRole("button", { name: "Withdraw" }));
    await vi.waitFor(() => expect(bodies).toEqual([{ archived: true, withdraw_current: true }]));
    // With no finalized version left, the row shows the newer draft.
    await vi.waitFor(() => expect(row).toHaveTextContent(/^Annual risk assessmentHistoryDrafted · 21 openOpen/));
  });
});
