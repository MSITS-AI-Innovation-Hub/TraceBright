// Reviewing a finished draft: the marks, the light table, the trace targets, deciding, editing, finalizing.
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi, beforeEach } from "vitest";
import type { Client, Transport } from "../api/client";
import type { Draft, Section } from "../api/types";
import { liveReadyView, readyView, renderRun, renderWith, sampleClient, sampleDraft } from "../test/render";
import { ConnectionBar } from "../components/ConnectionBar";
import { RunDesk } from "./RunDesk";

// The classic report, chosen in Settings, is what these tests are about.
beforeEach(() => localStorage.setItem("tracebright.reportView", "classic"));

const blockEl = (id: string) => document.getElementById(`block-${id}`)!;
const light = () => screen.getByRole("complementary", { name: "Light table" });

async function open(draft: Draft = sampleDraft(), client: Client = sampleClient()) {
  const result = renderRun(readyView(draft), client);
  await screen.findByRole("complementary", { name: "Light table" }, { timeout: 5000 });
  return result;
}

function savingClient(failFirst = 0) {
  const saved: Draft[] = [];
  let failures = failFirst;
  const client = sampleClient((inner): Transport => async (url, init) => {
    if (init.method === "PUT") {
      if (failures > 0) {
        failures -= 1;
        throw new TypeError("Failed to fetch");
      }
      saved.push(JSON.parse(String(init.body)));
    }
    return inner(url, init);
  });
  return { client, saved };
}

describe("the marks", () => {
  it("shows each mark with a glyph and words", async () => {
    const draft = sampleDraft();
    const steps = draft.sections[6].blocks;
    steps.find((b) => b.block_id === "7.1")!.basis = "practice_lesson";
    steps.find((b) => b.block_id === "7.7")!.edited_by_staff = true;
    await open(draft);

    const verified = within(blockEl("7.7")).getByRole("button", { name: "Citation, CRM-4.1, found word for word" });
    expect(verified).toHaveTextContent("CRM-4.1");
    expect(verified.querySelector("svg")).not.toBeNull();

    const missing = within(blockEl("7.6")).getByRole("button", { name: "Citation, 34 CFR 361.45(d)(5), needs review, not found" });
    expect(missing).toHaveTextContent("not found");
    expect(missing.querySelector("svg")).not.toBeNull();

    const none = within(blockEl("7.2")).getByRole("note", { name: "No authority identified" });
    expect(none.querySelector("svg")).not.toBeNull();

    const practice = within(blockEl("7.1")).getByRole("button", { name: /MDRS practice, from a staff edit/ });
    expect(practice.querySelector("svg")).not.toBeNull();

    const edited = within(blockEl("7.7")).getByRole("note", { name: "Edited by staff · re-checked" });
    expect(edited.querySelector("svg")).not.toBeNull();
  });

  it("puts a glyph beside each step number, so the page can be scanned for what needs attention", async () => {
    await open();
    expect(blockEl("7.6").querySelector(".blk-mark")).toHaveAttribute("title", "Needs review");
    expect(blockEl("7.2").querySelector(".blk-mark")).toHaveAttribute("title", "Item to decide");
    expect(blockEl("7.7").querySelector(".blk-mark")).toHaveAttribute("title", "Every quote found");
  });

  it("does not mark the title line for having no authority, where none is expected", async () => {
    await open();
    expect(within(blockEl("1.p1")).queryByRole("note", { name: "No authority identified" })).toBeNull();
    expect(within(blockEl("7.2")).getByRole("note", { name: "No authority identified" })).toBeInTheDocument();
  });

  it("adds the source's status after its citations", async () => {
    await open();
    await waitFor(() => expect(within(blockEl("3.b1")).getByText("2013 edition")).toBeInTheDocument());
    expect(within(blockEl("7.4")).getAllByText("synthetic").length).toBeGreaterThan(0);
    expect(within(blockEl("7.4")).getByText("status not confirmed")).toBeInTheDocument();
  });

  it("shows the quoted words at once on hover or focus, before any click", async () => {
    await open();
    const tick = within(blockEl("7.7")).getByRole("button", { name: /34 CFR 361.47\(a\)\(9\)/ });
    fireEvent.pointerEnter(tick, { pointerType: "mouse" });
    const peek = screen.getByRole("tooltip");
    expect(peek).toHaveTextContent("Found word for word");
    expect(peek).toHaveTextContent(/verification that the individual is compensated at or above the minimum wage/);
    expect(tick).toHaveAttribute("aria-describedby", peek.id);
    fireEvent.pointerLeave(tick, { pointerType: "mouse" });
    expect(screen.queryByRole("tooltip")).toBeNull();
  });
});

describe("before you rely on it", () => {
  it("says what was found, what was not and what needs a person, each row led by its mark", async () => {
    await open();
    const summary = within(light()).getByRole("region", { name: "Before you rely on it" });
    expect(summary).toHaveTextContent("49 of 50 quotes found word for word in their sources.");
    expect(summary).toHaveTextContent("Found means the words are there. It does not mean the step is right.");
    expect(summary).toHaveTextContent("1 quote needs review. Check it first.");
    expect(summary).toHaveTextContent("21 items need a staff decision, 6 to check first.");
    await waitFor(() => expect(summary).toHaveTextContent(/31 found quotes come from sources not confirmed in force/));
    expect(summary).toHaveTextContent(/26 synthetic examples/);
    expect(summary).toHaveTextContent("No staff edits yet.");
  });

  it("opens a finished draft at its top, still, not at the last section written", async () => {
    renderRun(liveReadyView());
    await screen.findByRole("complementary", { name: "Light table" }, { timeout: 5000 });
    expect(screen.getByRole("main").scrollTop).toBe(0);
    expect(document.querySelector(".summary")).not.toHaveClass("is-arriving");
    expect(document.querySelectorAll(".sec.is-landing")).toHaveLength(0);
  });

  it("says in one line how it was made, and that line leads back to the run drawn", async () => {
    renderRun(liveReadyView());
    const line = await screen.findByRole("link", { name: /^Made in .* for \$1\.38: 6 searches, 8 researchers, 6 writers, 50 quotes checked\. Show the run drawn\.$/ }, { timeout: 5000 });
    expect(line).toHaveAccessibleDescription("An estimate from list prices, not the bill: the lead 9¢, researchers 74¢, writers 55¢.");
    expect(line).toHaveAttribute("href", "#/runs/sample-new-procedure/made");
    expect(screen.getByRole("link", { name: "Replay how it was made" })).toBeInTheDocument();
    await userEvent.click(line);
    expect(window.location.hash).toBe("#/runs/sample-new-procedure/made");
  });

  it("shows a finished run on its stage when asked, settled, with the report one click away", async () => {
    const view = liveReadyView();
    const client = { ...sampleClient(), getRun: vi.fn(async () => JSON.parse(JSON.stringify(view))), getRunStatus: vi.fn(async () => ({ status: JSON.parse(JSON.stringify(view.status)), draft: null })) } as Client;
    renderWith(<RunDesk runId={view.status.run_id} finished />, client);
    expect(await screen.findByRole("heading", { name: /^Ready/ }, { timeout: 5000 })).toBeInTheDocument();
    expect(document.querySelectorAll(".rs-sec.is-ready")).toHaveLength(12);
    expect(screen.queryByRole("heading", { name: "Before you rely on it" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Open the report" }));
    expect(window.location.hash).toBe("#/runs/sample-new-procedure");
  });

  it("names the model that wrote the draft, in a few words, in one place", async () => {
    await open();
    // A draft made before modes: no mode, and the one model that wrote it, named from its label.
    expect(screen.getByRole("main")).toHaveTextContent("Drafted Nov 26, 2026.");
    expect(within(light()).getByText("Model: Opus 4.6", { selector: ".story-made" })).toBeInTheDocument();
    expect(screen.getAllByText(/Opus 4\.6/)).toHaveLength(1);
  });

  it("maps where the quotes come from, and opens a lit section from the map", async () => {
    renderRun(liveReadyView());
    await screen.findByRole("complementary", { name: "Light table" }, { timeout: 5000 });
    const map = within(light()).getByRole("group", { name: "Where the quotes come from" });
    expect(map).toHaveTextContent("34 CFR Part 361");
    expect(map).toHaveTextContent("12 read 13 quotes");
    await userEvent.click(within(map).getAllByRole("button", { name: /34 CFR 361.45.*open the source/ })[0]);
    expect(await within(light()).findByRole("heading", { name: "Development of the individualized plan for employment" })).toBeInTheDocument();
    expect(within(light()).getByText("4 quotes from this section")).toBeInTheDocument();
    expect(light().querySelectorAll("mark.q").length).toBeGreaterThanOrEqual(2);
  });

  it("opens the sections a source is quoted for when the run did not say which section a lit cell is", async () => {
    const view = liveReadyView();
    for (const s of view.status.sources!) delete s.found_refs;
    renderRun(view);
    await screen.findByRole("complementary", { name: "Light table" }, { timeout: 5000 });
    const map = within(light()).getByRole("group", { name: "Where the quotes come from" });
    await userEvent.click(within(map).getAllByRole("button", { name: "34 CFR Part 361: open the sections the draft quotes" })[0]);
    const list = within(light()).getByRole("region", { name: "34 CFR Part 361" });
    expect(list).toHaveTextContent("The draft quotes 7 sections of this source.");
    await userEvent.click(await within(list).findByRole("button", { name: /34 CFR 361.45.*Development of the individualized plan/ }));
    expect(await within(light()).findByRole("heading", { name: "Development of the individualized plan for employment" })).toBeInTheDocument();
    await userEvent.click(within(light()).getByRole("button", { name: "Back to the source" }));
    expect(within(light()).getByRole("region", { name: "34 CFR Part 361" })).toBeInTheDocument();
  });

  it("draws the map from the cited sections for a draft made before reading progress was kept", async () => {
    await open();
    const map = within(light()).getByRole("group", { name: "Where the quotes come from" });
    await waitFor(() => expect(map).toHaveTextContent("7 cited"));
    expect(map).not.toHaveTextContent("Read");
  });
});

describe("the light table", () => {
  it("opens a citation's section with the quoted words lit and the trace drawn to them", async () => {
    await open();
    const tick = within(blockEl("7.7")).getByRole("button", { name: /34 CFR 361.47\(a\)\(9\)/ });
    await userEvent.click(tick);
    const table = light();
    expect(await within(table).findByRole("heading", { name: "Record of services" })).toBeInTheDocument();
    expect(within(table).getByText("In force")).toBeInTheDocument();
    expect(within(table).getByText(/eCFR, retrieved Nov 26, 2026/)).toBeInTheDocument();
    expect(within(table).getByText(/Whether they support step 7.7 is for you to judge/)).toBeInTheDocument();
    const mark = table.querySelector("mark.is-sel")!;
    expect(mark.textContent).toMatch(/^verification that the individual is compensated at or above the minimum wage/);
    expect(mark).toHaveAttribute("data-trace-to");
    expect(tick).toHaveAttribute("data-trace-from", "cite");
    expect(tick).toHaveAttribute("aria-pressed", "true");
    expect(within(table).getByRole("link", { name: /Official page/ })).toHaveAttribute("href", "https://www.ecfr.gov/current/title-34/part-361");
  });

  it("lists every source of the selected step, and [ and ] move between them", async () => {
    await open();
    await userEvent.click(within(blockEl("7.6")).getByRole("button", { name: /CRM-3.1/ }));
    const list = within(light()).getByRole("list", { name: "Sources of step 7.6" });
    expect(within(list).getAllByRole("button")).toHaveLength(6);
    expect(within(list).getByRole("button", { name: /CRM-3.1/ })).toHaveAttribute("aria-current", "true");
    await userEvent.keyboard("]");
    expect(within(list).getByRole("button", { name: /CRM-3.2/ })).toHaveAttribute("aria-current", "true");
    await userEvent.keyboard("[[[[");
    expect(within(list).getByRole("button", { name: /34 CFR 361.45\(d\)\(5\)/ })).toHaveAttribute("aria-current", "true");
  });

  it("compares a quote that was not found with the closest words in the section", async () => {
    await open();
    await userEvent.click(within(blockEl("7.6")).getByRole("button", { name: /needs review/ }));
    const table = light();
    expect(await within(table).findByText("Not found in this section")).toBeInTheDocument();
    expect(within(table).getByText("The quoted words were not found in this section. Check the source before relying on this step.")).toBeInTheDocument();
    expect(within(table).getByText("The draft quoted")).toBeInTheDocument();
    const near = table.querySelector("mark.is-near")!;
    expect(near.textContent).toMatch(/^The individualized plan for employment is reviewed at least annually/);
    expect(Array.from(near.querySelectorAll(".d")).map((d) => d.textContent)).toEqual(["is", "annually", "and"]);
    expect(within(blockEl("7.6")).getByText(/The quoted words were not found in this section/)).toBeInTheDocument();
  });

  it("goes back with Escape and gives focus back to the citation", async () => {
    await open();
    const tick = within(blockEl("7.5")).getByRole("button", { name: /CRM-2.1/ });
    await userEvent.click(tick);
    await within(light()).findByRole("heading", { name: "Eligible" });
    await userEvent.keyboard("{Escape}");
    expect(within(light()).getByRole("heading", { name: "Before you rely on it" })).toBeInTheDocument();
    expect(tick).toHaveFocus();
  });

  it("moves between parts with J and K", async () => {
    await open();
    await userEvent.click(blockEl("7.5"));
    expect(blockEl("7.5")).toHaveClass("is-sel");
    await userEvent.keyboard("j");
    expect(blockEl("7.6")).toHaveClass("is-sel");
    expect(blockEl("7.6")).toHaveFocus();
    await userEvent.keyboard("kk");
    expect(blockEl("7.4")).toHaveClass("is-sel");
  });

  it("names an MDRS document that has no web address, and says what its status means", async () => {
    const mdrs: Section = {
      source_id: "mdrs-draft",
      section_id: "s1",
      citation: "MDRS working draft, Overview",
      heading: "Overview",
      text: "verification that the individual is compensated at or above the minimum wage and more.",
      kind: "practice",
      jurisdiction: "mdrs",
      status: "unknown",
      status_note: "MDRS working draft.",
      url: "s3://library/mdrs-draft",
      retrieved: "2026-10-13",
      origin: "library",
    };
    await open(sampleDraft(), { ...sampleClient(), getSection: async () => mdrs });
    await userEvent.click(within(blockEl("7.7")).getByRole("button", { name: /34 CFR 361.47\(a\)\(9\)/ }));
    expect(await within(light()).findByText("MDRS document, retrieved Oct 13, 2026")).toBeInTheDocument();
    expect(light()).toHaveTextContent("and whether a source marked “status not confirmed” can be relied on, is for you to judge.");
  });

  it("says so when the lesson a practice part followed has since been removed", async () => {
    const draft = sampleDraft();
    draft.lessons_applied = ["lesson-gone"];
    draft.sections[6].blocks.find((b) => b.block_id === "7.1")!.basis = "practice_lesson";
    await open(draft);
    await userEvent.click(within(blockEl("7.1")).getByRole("button", { name: /MDRS practice/ }));
    expect(await within(light()).findByText(/no longer in Lessons/)).toBeInTheDocument();
  });

  it("shows the edit a practice part came from", async () => {
    const draft = sampleDraft();
    draft.lessons_applied = ["lesson-sample-1"];
    draft.sections[6].blocks.find((b) => b.block_id === "7.1")!.basis = "practice_lesson";
    await open(draft);
    await userEvent.click(within(blockEl("7.1")).getByRole("button", { name: /MDRS practice, from a staff edit on Nov 24, 2026/ }));
    const view = within(light()).getByRole("region", { name: "MDRS practice" });
    expect(await within(view).findByText("6 files per counselor per quarter;")).toBeInTheDocument();
  });
});

describe("long parts", () => {
  it("folds a long list of sources but always shows the ones that need review", async () => {
    const draft = sampleDraft();
    const block = draft.sections[2].blocks.find((b) => b.block_id === "3.b4")!;
    block.citations[10] = { ...block.citations[10], check: "not_verified", reason: "quote_not_found" };
    await open(draft);
    const el = blockEl("3.b4");
    const ticks = () => within(el).getAllByRole("button", { name: /^Citation,/ });
    expect(ticks()).toHaveLength(4);
    expect(ticks().some((c) => /needs review/.test(c.getAttribute("aria-label")!))).toBe(true);
    await userEvent.click(within(el).getByRole("button", { name: "Show 9 more sources" }));
    expect(ticks()).toHaveLength(13);
    await userEvent.click(within(el).getByRole("button", { name: "Show fewer sources" }));
    expect(ticks()).toHaveLength(4);
  });

  it("shows the first lines of a very long part until asked", async () => {
    const draft = sampleDraft();
    draft.sections[2].blocks[0].text = "A long list of authorities; ".repeat(40);
    await open(draft);
    const id = draft.sections[2].blocks[0].block_id;
    expect(blockEl(id).querySelector(".is-clamped")).not.toBeNull();
    await userEvent.click(within(blockEl(id)).getByRole("button", { name: /Show all of this/ }));
    expect(blockEl(id).querySelector(".is-clamped")).toBeNull();
  });

  it("lists a step with 27 citations in the light table without losing the one picked", async () => {
    const draft = sampleDraft();
    const block = draft.sections[2].blocks.find((b) => b.block_id === "3.b4")!;
    while (block.citations.length < 27) block.citations.push({ ...block.citations[block.citations.length % 13] });
    await open(draft);
    await userEvent.click(within(blockEl("3.b4")).getAllByRole("button", { name: /^Citation,/ })[0]);
    const list = within(light()).getByRole("list", { name: "Sources of section 3, item 4" });
    expect(within(list).getAllByRole("button")).toHaveLength(27);
    expect(list).toHaveClass("is-long");
  });
});

describe("only the parts to check", () => {
  it("hides parts whose quotes were all found", async () => {
    await open();
    expect(blockEl("7.7")).not.toBeNull();
    await userEvent.click(screen.getByRole("radio", { name: /Only parts to check/ }));
    expect(document.getElementById("block-7.7")).toBeNull();
    expect(blockEl("7.6")).toBeInTheDocument();
    expect(blockEl("7.1")).toBeInTheDocument();
    expect(screen.getByText(/Showing only the 10 parts to check/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Show everything" }));
    expect(blockEl("7.7")).toBeInTheDocument();
  });
});

describe("section 12", () => {
  it("groups the items by what to check first", async () => {
    await open();
    expect(Array.from(document.querySelectorAll(".fl-group-h")).map((h) => h.textContent)).toEqual([
      "Citations that need review 1Check first",
      "Conflicting references 1Check first",
      "Outdated references 4Check first",
      "Missing references 6",
      "Open questions 9",
    ]);
  });

  it("goes to an item's step", async () => {
    await open();
    await userEvent.click(within(document.getElementById("flag-flag-21")!).getByRole("button", { name: "Go to step 7.6" }));
    await waitFor(() => expect(blockEl("7.6")).toHaveFocus());
  });

  it("opens an item to decide from the list", async () => {
    await open();
    await userEvent.click(within(document.getElementById("flag-flag-12")!).getByRole("button", { name: "Decide" }));
    const decide = within(light()).getByRole("region", { name: /Decide/ });
    expect(decide).toHaveTextContent("Question for staff");
    expect(decide).toHaveTextContent("Who can answer:");
  });
});

describe("deciding one at a time", () => {
  it("starts with what decides whether a step can be relied on, and moves on after each decision", async () => {
    await open();
    await userEvent.click(screen.getByRole("button", { name: /Decide items/ }));
    let decide = within(light()).getByRole("region", { name: /Decide/ });
    expect(decide).toHaveTextContent("1 of 21");
    expect(decide).toHaveTextContent("Quote not found");
    expect(decide).toHaveTextContent("Check first");
    expect(within(decide).getByRole("button", { name: "Step 7.6" })).toHaveAttribute("data-trace-to");
    expect(blockEl("7.6")).toHaveAttribute("data-trace-from", "item");
    expect(decide).toHaveTextContent("The closest words in the section");
    expect(decide).toHaveTextContent("Resolving records your decision");

    await userEvent.type(within(decide).getByLabelText(/Your note/), "Checked § 361.45 myself.");
    await userEvent.click(within(decide).getByRole("button", { name: "Mark resolved" }));
    decide = within(light()).getByRole("region", { name: /Decide/ });
    expect(decide).toHaveTextContent("2 of 21");
    expect(decide).toHaveTextContent("Sources disagree");
    expect(decide).toHaveTextContent("1 decided");
    expect(decide).not.toHaveTextContent("Resolving records your decision");
    expect(screen.getByRole("button", { name: /Decide items/ })).toHaveTextContent("20");
    expect(within(decide).getByRole("heading", { name: /Sources disagree/ })).toHaveFocus();
    expect(screen.getByText("Resolved (1)")).toBeInTheDocument();
    expect(screen.getByText("Note: Checked § 361.45 myself.")).toBeInTheDocument();

    await userEvent.click(within(decide).getByRole("button", { name: "Skip" }));
    expect(within(light()).getByRole("region", { name: /Decide/ })).toHaveTextContent("3 of 21");
    expect(within(light()).getByRole("button", { name: /Item 2, Sources disagree, skipped/ })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Previous item" }));
    expect(within(light()).getByRole("region", { name: /Decide/ })).toHaveTextContent("2 of 21");
  });

  it("works from the keyboard: R resolves, J and K move, E edits the step", async () => {
    await open();
    await userEvent.click(screen.getByRole("button", { name: /Decide items/ }));
    await userEvent.keyboard("r");
    expect(within(light()).getByRole("region", { name: /Decide/ })).toHaveTextContent("2 of 21");
    await userEvent.keyboard("j");
    expect(within(light()).getByRole("region", { name: /Decide/ })).toHaveTextContent("3 of 21");
    await userEvent.keyboard("k");
    expect(within(light()).getByRole("region", { name: /Decide/ })).toHaveTextContent("2 of 21");
    await userEvent.keyboard("e");
    await waitFor(() => expect(within(blockEl("7.4")).getByRole("textbox")).toHaveFocus());
  });

  it("opens an item's source and comes back to the item", async () => {
    await open();
    await userEvent.click(screen.getByRole("button", { name: /Decide items/ }));
    await userEvent.click(within(light()).getByRole("button", { name: "Open the source" }));
    expect(await within(light()).findByText("Not found in this section")).toBeInTheDocument();
    await userEvent.click(within(light()).getByRole("button", { name: "Back to the item" }));
    expect(within(light()).getByRole("region", { name: /Decide/ })).toHaveTextContent("1 of 21");
  });

  it("says when every item has a decision, and offers to finalize", async () => {
    const draft = sampleDraft();
    draft.flags = draft.flags.filter((f) => f.flag_id === "flag-1");
    await open(draft);
    await userEvent.click(within(blockEl("7.1")).getByRole("button", { name: "1 item to decide" }));
    const decide = within(light()).getByRole("region", { name: /Decide/ });
    expect(decide).toHaveTextContent("No authority found");
    expect(within(decide).getByRole("button", { name: "Step 7.1" })).toBeInTheDocument();
    await userEvent.click(within(decide).getByRole("button", { name: "Mark resolved" }));
    expect(within(light()).getByRole("heading", { name: "Every item has a decision" })).toBeInTheDocument();
    await userEvent.click(within(light()).getByRole("button", { name: "Finalize…" }));
    expect(within(light()).getByRole("dialog", { name: "Finalize this procedure?" })).toBeInTheDocument();
  });
});

describe("the server's check after a save", () => {
  it("replaces the page's marks: an edited step that no longer passes shows needs review", async () => {
    const client = sampleClient((inner): Transport => async (url, init) => {
      if (init.method !== "PUT") return inner(url, init);
      const sent = JSON.parse(String(init.body)) as Draft;
      const step = sent.sections[6].blocks.find((b) => b.block_id === "7.7")!;
      step.citations = step.citations.map((c) => ({ ...c, check: "not_verified", reason: "number_not_in_quote" }));
      sent.flags.push({ flag_id: "flag-server-1", type: "number_not_in_quote", block_id: "7.7", text: "The step says 30 days; the quoted words do not.", raised_by: "code", resolved: false, resolution_note: null });
      return new Response(JSON.stringify({ saved: "2026-11-27T10:00:00Z", draft: sent }), { status: 200 });
    });
    await open(sampleDraft(), client);
    await userEvent.click(within(blockEl("7.7")).getByRole("button", { name: "Edit step 7.7" }));
    await userEvent.type(screen.getByRole("textbox", { name: "Step 7.7 text" }), " Within 30 days.");
    await userEvent.keyboard("{Enter}");
    expect(within(blockEl("7.7")).getByRole("note", { name: "Edited by staff · not yet re-checked" })).toBeInTheDocument();
    await waitFor(() => expect(within(blockEl("7.7")).getAllByRole("button", { name: /needs review/ })).toHaveLength(2), { timeout: 2500 });
    expect(within(blockEl("7.7")).getAllByText('The step says "30", but the quoted source text does not.')).toHaveLength(2);
    expect(within(blockEl("7.7")).getByRole("note", { name: "Edited by staff" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Decide items/ })).toHaveTextContent("22");
    expect(screen.getByText("Saved")).toBeInTheDocument();
  });
});

describe("editing in place", () => {
  afterEach(() => vi.useRealTimers());

  it("re-checks an edit that keeps its numbers and says so", async () => {
    const { client, saved } = savingClient();
    await open(sampleDraft(), client);
    await userEvent.click(within(blockEl("7.7")).getByRole("button", { name: "Edit step 7.7" }));
    await userEvent.type(screen.getByRole("textbox", { name: "Step 7.7 text" }), " Check the pay stub.");
    await userEvent.keyboard("{Enter}");
    await waitFor(() => expect(within(blockEl("7.7")).getByRole("note", { name: "Edited by staff · re-checked" })).toBeInTheDocument(), { timeout: 2500 });
    expect(within(blockEl("7.7")).queryByRole("button", { name: /needs review/ })).toBeNull();
    expect(saved[0].sections[6].blocks.find((b) => b.block_id === "7.7")).toMatchObject({ edited_by_staff: true, text: expect.stringMatching(/Check the pay stub\.$/) });
  });

  it("opens the editor from a selected step with E, and from a double click", async () => {
    await open();
    await userEvent.click(blockEl("7.2"));
    await userEvent.keyboard("e");
    expect(within(blockEl("7.2")).getByRole("textbox", { name: "Step 7.2 text" })).toHaveFocus();
    await userEvent.keyboard("{Escape}");
    expect(within(blockEl("7.2")).queryByRole("textbox")).toBeNull();
    await userEvent.dblClick(blockEl("7.3").querySelector(".blk-text")!);
    expect(within(blockEl("7.3")).getByRole("textbox", { name: "Step 7.3 text" })).toBeInTheDocument();
  });

  it("puts back TraceBright's words from the step menu", async () => {
    await open();
    const original = blockEl("7.7").querySelector(".blk-text")!.textContent;
    await userEvent.click(within(blockEl("7.7")).getByRole("button", { name: "Edit step 7.7" }));
    await userEvent.type(screen.getByRole("textbox", { name: "Step 7.7 text" }), " Within 30 days.");
    await userEvent.keyboard("{Enter}");
    await userEvent.click(screen.getByRole("button", { name: "Change step 7.7" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Put back TraceBright’s words" }));
    expect(blockEl("7.7").querySelector(".blk-text")!.textContent).toBe(original);
    expect(within(blockEl("7.7")).queryByRole("note", { name: /Edited by staff/ })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Change step 7.7" }));
    expect(screen.queryByRole("menuitem", { name: "Put back TraceBright’s words" })).toBeNull();
  });

  it("keeps a failed save in the browser, shows the bar and tries again", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const { client, saved } = savingClient(1);
    renderWith(
      <>
        <ConnectionBar />
        <RunDesk runId="sample-new-procedure" />
      </>,
      { ...client, getRun: async () => readyView() } as Client,
    );
    await screen.findByRole("complementary", { name: "Light table" }, { timeout: 5000 });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await user.click(within(blockEl("7.2")).getByRole("button", { name: "Edit step 7.2" }));
    await user.type(screen.getByRole("textbox", { name: "Step 7.2 text" }), " Today.");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1100);
    });
    expect(screen.getByText("Not saved, trying again")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("Cannot reach TraceBright. Your edits are kept in this browser and will be saved when the connection returns.");
    expect(localStorage.getItem("tracebright.pending.sample-new-procedure")).toContain("Today.");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5100);
    });
    expect(saved).toHaveLength(1);
    expect(screen.getByText("Saved")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(localStorage.getItem("tracebright.pending.sample-new-procedure")).toBeNull();
  });

  it("does not allow editing a finalized draft", async () => {
    const draft = sampleDraft();
    draft.state = "finalized";
    await open(draft);
    expect(within(blockEl("7.7")).queryByRole("button", { name: /^Edit/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "Finalize…" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Decide" })).toBeNull();
    expect(screen.queryByRole("button", { name: /Change step/ })).toBeNull();
    expect(within(blockEl("7.1")).getByText("1 open item, listed in section 12")).toBeInTheDocument();
  });

  it("adds a step and deletes a step", async () => {
    await open();
    await userEvent.click(screen.getByRole("button", { name: "Change step 7.2" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Add a step below" }));
    await userEvent.type(screen.getByRole("textbox", { name: "Step 7.3 text" }), "The Program Auditor tells the counselor.");
    await userEvent.keyboard("{Enter}");
    expect(screen.getByText("The Program Auditor tells the counselor.")).toBeInTheDocument();
    expect(document.querySelectorAll("#sec-7 .blk-step").length).toBe(12);
    await userEvent.click(screen.getByRole("button", { name: "Change step 7.4" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Delete step" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Delete" }));
    expect(document.querySelectorAll("#sec-7 .blk-step").length).toBe(11);
  });

  it("adds a staff note", async () => {
    await open();
    await userEvent.click(screen.getByRole("button", { name: "Change step 7.2" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Add a note" }));
    await userEvent.type(screen.getByRole("textbox", { name: "Staff note text" }), "Ask the district first.");
    await userEvent.keyboard("{Enter}");
    expect(screen.getByText("Ask the district first.").closest(".blk")).toHaveClass("blk-note");
  });
});

describe("finalize and Word", () => {
  it("lists what stays open and the edits that will be remembered", async () => {
    await open();
    await userEvent.click(within(blockEl("7.1")).getByRole("button", { name: "Edit step 7.1" }));
    const box = screen.getByRole("textbox", { name: "Step 7.1 text" });
    await userEvent.clear(box);
    await userEvent.type(box, "The Director of Program Evaluation sets the sample parameters: 6 files per counselor per quarter.");
    await userEvent.keyboard("{Enter}");
    await userEvent.click(screen.getByRole("button", { name: "Finalize…" }));
    const dialog = within(light()).getByRole("dialog", { name: "Finalize this procedure?" });
    expect(dialog).toHaveTextContent("21 items are still open");
    expect(dialog).toHaveTextContent("1 citation needs review");
    expect(dialog).toHaveTextContent("9 open questions");
    expect(dialog).toHaveTextContent("They stay listed in section 12 and in the Word file.");
    expect(dialog).toHaveTextContent("TraceBright will remember 1 of your edits as MDRS practice:");
    const lesson = within(dialog).getAllByRole("listitem").at(-1)!;
    expect(lesson).toHaveTextContent(/Step 7.1:.*6 files per counselor per quarter/);
    expect(lesson).toHaveTextContent("[selection method — to be set]");
    expect(dialog).toHaveTextContent("You can stop it using a lesson at any time on the Lessons page.");
    expect(within(dialog).getByRole("heading", { name: "Finalize this procedure?" })).toHaveFocus();
  });

  it("after finalizing, the stamp changes and editing is off", async () => {
    await open();
    await userEvent.click(screen.getByRole("button", { name: "Finalize…" }));
    await userEvent.click(within(light()).getByRole("button", { name: "Finalize with 21 open items" }));
    expect(await within(light()).findByRole("heading", { name: "Finalized by staff" })).toBeInTheDocument();
    expect(light()).toHaveTextContent("21 open items stay listed in section 12 and in the Word file.");
    expect(screen.getAllByText("Finalized").length).toBeGreaterThan(0);
    expect(screen.queryByText("Advisory draft")).toBeNull();
    expect(screen.getByText(/Finalized by staff, /)).toBeInTheDocument();
    expect(within(blockEl("7.7")).queryByRole("button", { name: /^Edit/ })).toBeNull();
  });

  it("says plainly when the edits could not be learned from", async () => {
    const client = sampleClient();
    await open(sampleDraft(), {
      ...client,
      finalize: async (runId: string, draft: Draft) => ({
        ...(await client.finalize(runId, draft)),
        lessons: [],
        notice: "The draft is finalized, but TraceBright could not save what it learned from your edits.",
      }),
    });
    await userEvent.click(screen.getByRole("button", { name: "Finalize…" }));
    await userEvent.click(within(light()).getByRole("button", { name: "Finalize with 21 open items" }));
    expect(await screen.findByText(/could not save what it learned from your edits/)).toBeInTheDocument();
  });

  it("downloads Word from the link the server gives", async () => {
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    await open(sampleDraft(), { ...sampleClient(), wordLink: async () => ({ url: "https://files.example.test/procedure.docx" }) });
    await userEvent.click(screen.getByRole("button", { name: "Download Word" }));
    await waitFor(() => expect(click).toHaveBeenCalledOnce());
    expect((click.mock.contexts[0] as HTMLAnchorElement).href).toBe("https://files.example.test/procedure.docx");
    click.mockRestore();
  });
});

describe("the command menu", () => {
  it("opens with Ctrl+K, finds a section by name and goes there", async () => {
    await open();
    await userEvent.keyboard("{Control>}k{/Control}");
    const menu = await screen.findByRole("dialog", { name: "Commands" });
    const box = within(menu).getByRole("combobox");
    expect(box).toHaveFocus();
    await userEvent.type(box, "proced");
    expect(within(menu).getAllByRole("option").map((o) => o.textContent)).toEqual(["7  Procedure"]);
    await userEvent.keyboard("{Enter}");
    expect(screen.queryByRole("dialog", { name: "Commands" })).toBeNull();
    await waitFor(() => expect(document.querySelector("#sec-7 .sec-h")).toHaveFocus());
  });

  it("opens the items to decide", async () => {
    await open();
    await userEvent.keyboard("{Control>}k{/Control}");
    await userEvent.type(await screen.findByRole("combobox"), "decide");
    await userEvent.keyboard("{Enter}");
    await waitFor(() => expect(within(light()).getByRole("region", { name: /Decide/ })).toHaveTextContent("1 of 21"));
  });
});
