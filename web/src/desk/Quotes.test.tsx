// The report, quotes beside (the default): one number for each quoted passage, the quotes read across, a source
// opened over the quotes column, tags for states and buttons only under the part in focus, and every real function
// of the classic report (deciding, editing, help, finalizing) kept.
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Client, Transport } from "../api/client";
import { daggerWords } from "../api/messages";
import type { Draft } from "../api/types";
import { liveReadyView, readyView, renderRun, sampleClient, sampleDraft } from "../test/render";
import { Chip } from "./quotes/marks";

const part = (id: string) => document.getElementById(`block-${id}`)!;
const page = () => screen.getByRole("complementary", { name: /Source|Open item|Finalize/ });

async function open(view = liveReadyView(), client: Client = sampleClient()) {
  const result = renderRun(view, client);
  await screen.findByRole("main", { name: "The report" }, { timeout: 5000 });
  return result;
}

async function pass(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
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

describe("the report, quotes beside", () => {
  afterEach(() => vi.useRealTimers());

  it("opens by default, with the summary in one ruled band at the head", async () => {
    await open();
    const facts = screen.getByRole("group", { name: "Before you rely on it" });
    expect(facts).toHaveTextContent(/Quoted passages 30/);
    expect(facts).toHaveTextContent(/Found\s*29/);
    expect(facts).toHaveTextContent(/Needs review\s*1(?!\d)/);
    expect(facts).toHaveTextContent(/Open items 21/);
    expect(facts).toHaveTextContent(/To decide\s*21/);
    // The figures are text, not buttons.
    expect(within(facts).queryByRole("button")).toBeNull();
    // No light table and no connecting line.
    expect(screen.queryByRole("complementary", { name: "Light table" })).toBeNull();
    expect(document.querySelector(".trace")).toBeNull();
  });

  it("numbers each quoted passage once, the Word file's numbers, with the signs the Word file uses", async () => {
    await open();
    const miss = within(part("7.6")).getByRole("button", { name: /^Citation 27, 34 CFR 361\.45\(d\)\(5\), needs review\. Open the source$/ });
    expect(miss.querySelector("svg")).not.toBeNull();
    expect(miss).toHaveTextContent(/^27$/);
    // A source not confirmed in force for another reason is a plain number; its name and the tag by its quote say why.
    expect(within(part("7.6")).getByRole("button", { name: /^Citation 15, CRM-3\.1, found word for word, synthetic\. Open the source$/ })).toHaveTextContent(/^15$/);
    // An older edition, proposed or repealed carries the dagger, and its name and tooltip say it in words.
    const [older] = await screen.findAllByRole("button", { name: /^Citation 2, .*, found word for word, from an older edition\. Open the source$/ });
    expect(older).toHaveTextContent(/^2†$/);
    expect(older.getAttribute("title")).toMatch(/, from an older edition: check the current law$/);
    expect(screen.getByRole("main", { name: "The report" }).textContent).not.toContain("°");
    // The same passage cited again keeps its number.
    expect(within(part("3.b4")).getAllByRole("button", { name: /^Citation 15,/ }).length).toBeGreaterThan(0);
  });

  it("shows both marks on a passage that needs review and is from a repealed text, the triangle first", () => {
    render(<Chip n={29} state="review" label="Rule 1.2" qualifier="repealed" dagger={daggerWords("repealed")} onClick={() => {}} />);
    const chip = screen.getByRole("button", { name: "Citation 29, Rule 1.2, needs review, from a repealed text. Open the source" });
    expect(chip.firstElementChild?.tagName.toLowerCase()).toBe("svg");
    expect(chip).toHaveTextContent(/^29†$/);
  });

  it("shows three quotes beside a part, one that needs review always among them, the rest folded", async () => {
    await open();
    const notes = part("7.6").querySelectorAll(".qb-note");
    expect(notes).toHaveLength(3);
    expect(Array.from(notes).some((n) => n.classList.contains("is-review"))).toBe(true);
    expect(within(part("7.6")).getByText("+3 more")).toBeInTheDocument();
    expect(within(part("7.6")).getByText("Needs review")).toBeInTheDocument();
  });

  it("opens a found citation's source over the quotes column, its words lit, and gives focus back on Escape", async () => {
    await open();
    const chip = within(part("7.7")).getByRole("button", { name: /^Citation 28,/ });
    await userEvent.click(chip);
    const src = page();
    expect(within(src).getByRole("heading", { name: "Step 7.7" })).toBeInTheDocument();
    expect(within(src).getByText("Found word for word")).toBeInTheDocument();
    await waitFor(() => expect(src.querySelector("mark.lit")).toHaveTextContent("compensated at or above the minimum wage"));
    expect(chip).toHaveAttribute("aria-pressed", "true");
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("complementary", { name: /Source/ })).toBeNull();
    await waitFor(() => expect(chip).toHaveFocus());
  });

  it("compares a quote that needs review with the closest words, and can use the source's words and put the earlier back", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const { client, saved } = savingClient();
    await open(readyView(sampleDraft()), client);
    await user.click(within(part("7.6")).getByRole("button", { name: /^Citation 27,/ }));
    const src = page();
    expect(within(src).getByText("Needs review")).toBeInTheDocument();
    expect(within(src).getByText("Quote not in this section")).toBeInTheDocument();
    expect(within(src).getByText("Draft quoted")).toBeInTheDocument();
    await waitFor(() => expect(src.querySelector("mark.near")).not.toBeNull());
    expect(src.querySelector("mark.near u")).not.toBeNull();
    await user.click(within(src).getByRole("button", { name: "Use the source’s words" }));
    expect(within(src).getByText("Being checked")).toBeInTheDocument();
    await user.click(within(src).getByRole("button", { name: "Put the earlier quote back" }));
    expect(within(src).getByText("Needs review")).toBeInTheDocument();
    await pass(1500);
    await waitFor(() => expect(saved.length).toBeGreaterThan(0));
  });

  it("shows buttons only under the part in focus", async () => {
    await open();
    expect(document.querySelectorAll(".p-acts button")).toHaveLength(0);
    await userEvent.click(part("7.6").querySelector(".txt")!);
    const row = within(part("7.6")).getByRole("group", { name: "Actions for Step 7.6" });
    expect(within(row).getAllByRole("button").map((b) => b.textContent)).toEqual(["Decide", "Open source ↵", "Edit E", ""]);
    expect(within(row).getByRole("button", { name: "More for Step 7.6" })).toBeInTheDocument();
    expect(document.querySelectorAll(".p-acts button").length).toBe(4);
    // Every status is a tag: no tag is a button.
    for (const tag of document.querySelectorAll(".qb-tag")) expect(tag.closest("button:not(.qb-note):not(.qb-fl)")).toBeNull();
  });

  it("moves with J and K, opens a part's source with Enter, steps through its citations with ] and [", async () => {
    await open();
    await userEvent.keyboard("j");
    await waitFor(() => expect(part("1.p1")).toHaveFocus());
    await userEvent.click(part("7.6").querySelector(".txt")!);
    part("7.6").focus();
    await userEvent.keyboard("{Enter}");
    // Enter opens the citation that needs review first.
    expect(within(page()).getByText("Needs review")).toBeInTheDocument();
    expect(within(page()).getByText("6 of 6")).toBeInTheDocument();
    await userEvent.keyboard("]");
    expect(within(page()).getByText("1 of 6")).toBeInTheDocument();
    await userEvent.keyboard("k");
    await waitFor(() => expect(part("7.5")).toHaveFocus());
    expect(within(page()).getByRole("heading", { name: "Step 7.5" })).toBeInTheDocument();
  });

  it("decides an item with a note from the To do tab, and N goes to the next open item", async () => {
    await open();
    await userEvent.click(screen.getByRole("tab", { name: /To do/ }));
    const list = screen.getByRole("tabpanel");
    expect(within(list).getByText("Check first")).toBeInTheDocument();
    await userEvent.click(within(list).getAllByRole("button")[0]);
    const item = page();
    expect(within(item).getByText("To decide")).toBeInTheDocument();
    expect(within(item).getByText("1 of 21")).toBeInTheDocument();
    await userEvent.type(within(item).getByLabelText(/Note, optional/), "Checked the quote myself.");
    await userEvent.click(within(item).getByRole("button", { name: /Mark resolved/ }));
    expect(within(page()).getByText("Resolved")).toBeInTheDocument();
    expect(within(page()).getByText("Checked the quote myself.")).toBeInTheDocument();
    expect(document.querySelector(".left-h")).toHaveTextContent("1 of 21 decided");
    await userEvent.keyboard("n");
    expect(within(page()).getByText("2 of 21")).toBeInTheDocument();
    expect(within(page()).getByText("To decide")).toBeInTheDocument();
  });

  it("edits a part in place, keeps it with Enter, puts back the words with Escape, and shows the server's re-check", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const { client, saved } = savingClient();
    await open(readyView(sampleDraft()), client);
    await user.click(part("7.2").querySelector(".txt")!);
    await user.keyboard("e");
    const box = within(part("7.2")).getByRole("textbox", { name: "Words of Step 7.2" });
    await user.type(box, " Tell the District Manager.");
    await user.keyboard("{Enter}");
    expect(part("7.2")).toHaveTextContent("Tell the District Manager.");
    expect(within(part("7.2")).getByText("Edited by staff")).toBeInTheDocument();
    await pass(1500);
    await waitFor(() => expect(saved).toHaveLength(1));
    expect(screen.getByText("Saved")).toBeInTheDocument();
    // Escape puts back the words from before this edit.
    await user.keyboard("e");
    const again = within(part("7.2")).getByRole("textbox", { name: "Words of Step 7.2" });
    await user.type(again, " And the counselor.");
    await user.keyboard("{Escape}");
    expect(part("7.2")).not.toHaveTextContent("And the counselor.");
    expect(part("7.2")).toHaveTextContent("Tell the District Manager.");
  });

  it("keeps a failed save in the browser, says so as a stop, and tries again", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const { client, saved } = savingClient(1);
    await open(readyView(sampleDraft()), client);
    await user.dblClick(part("7.2").querySelector(".txt")!);
    await user.type(within(part("7.2")).getByRole("textbox"), " (draft)");
    await user.keyboard("{Enter}");
    await pass(1500);
    expect(await screen.findByText("Not saved, trying again")).toBeInTheDocument();
    await pass(5500);
    await waitFor(() => expect(saved).toHaveLength(1));
    expect(screen.getByText("Saved")).toBeInTheDocument();
  });

  it("puts back TraceBright's words from the part's More menu", async () => {
    const draft = sampleDraft();
    const before = draft.sections[6].blocks.find((b) => b.block_id === "7.2")!.text;
    await open(readyView(draft));
    await userEvent.dblClick(part("7.2").querySelector(".txt")!);
    await userEvent.type(within(part("7.2")).getByRole("textbox"), " Changed.");
    await userEvent.keyboard("{Enter}");
    await userEvent.click(within(part("7.2")).getByRole("button", { name: "More for Step 7.2" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Put back TraceBright’s words" }));
    expect(part("7.2").querySelector(".txt")).toHaveTextContent(before.replace(/\[|\]/g, "").slice(0, 40));
    expect(within(part("7.2")).queryByText("Edited by staff")).toBeNull();
  });

  it("looks for a source for a part with no authority and adds a suggestion that only the server's check marks", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await open(readyView(sampleDraft()));
    await user.click(part("7.p1").querySelector(".txt")!);
    await user.click(within(part("7.p1")).getByRole("button", { name: "Look for a source" }));
    await user.click(within(page()).getByRole("button", { name: "Look for a source" }));
    await pass(12_500);
    const found = within(page()).getByRole("region", { name: "Sources that could support this part" });
    await user.click(within(found).getAllByRole("button", { name: "Add this source" })[0]);
    expect(within(part("7.p1")).getByRole("button", { name: /^Citation \d+, .*, being checked\. Open the source$/ })).toBeInTheDocument();
    await pass(1500);
    await waitFor(() => expect(within(part("7.p1")).getByRole("button", { name: /^Citation \d+, .*, found word for word.*\. Open the source$/ })).toBeInTheDocument());
  });

  it("finalizes, then is locked: no editing, the bar says so", async () => {
    const draft = sampleDraft();
    draft.flags = draft.flags.map((f) => ({ ...f, resolved: true }));
    await open(readyView(draft));
    expect(screen.getByRole("group", { name: "Before you rely on it" })).toHaveTextContent(/To decide\s*0/);
    await userEvent.click(screen.getByRole("button", { name: "Finalize…" }));
    await userEvent.click(within(page()).getByRole("button", { name: "Finalize" }));
    expect(await screen.findByText(/Finalized by staff,/)).toBeInTheDocument();
    expect(within(page()).getByRole("heading", { name: "Finalized by staff" })).toBeInTheDocument();
    await userEvent.click(part("7.6").querySelector(".txt")!);
    const row = within(part("7.6")).getByRole("group", { name: "Actions for Step 7.6" });
    expect(within(row).queryByRole("button", { name: /Edit/ })).toBeNull();
    expect(within(row).getByRole("button", { name: /Open source/ })).toBeInTheDocument();
  });

  it("names an older draft's model beside the made-in line and offers no replay", async () => {
    const getTimeline = vi.fn();
    renderRun(readyView(), { ...sampleClient(), getTimeline } as unknown as Client);
    await screen.findByRole("main", { name: "The report" }, { timeout: 5000 });
    expect(screen.getByText("Model: Opus 4.6", { selector: ".story-made" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Replay how it was made" })).toBeNull();
  });

  it("shows a part with many citations: every chip in the text, three quotes and the rest folded", async () => {
    const draft = sampleDraft();
    const pool = draft.sections.flatMap((s) => s.blocks).flatMap((b) => b.citations).filter((c) => c.check === "verified");
    const crowded = draft.sections[2].blocks.find((b) => b.block_id === "3.b4")!;
    for (let i = 0; crowded.citations.length < 24; i++) crowded.citations.push({ ...pool[i % pool.length] });
    await open(readyView(draft));
    expect(part("3.b4").querySelectorAll(".refs .qb-ref")).toHaveLength(24);
    expect(part("3.b4").querySelectorAll(".qb-note")).toHaveLength(3);
    expect(within(part("3.b4")).getByText("+21 more")).toBeInTheDocument();
  });

  it("lists the sources each once, with their numbered passages and the parts citing them", async () => {
    await open();
    const sources = document.getElementById("sec-sources")!.closest("section")!;
    expect(within(sources).getByText("34 CFR Part 361")).toBeInTheDocument();
    const item = sources.querySelector("#q-27")!;
    expect(item).toHaveTextContent("Needs review");
    expect(within(item as HTMLElement).getByRole("button", { name: "Step 7.6" })).toBeInTheDocument();
  });

  it("is replaced by the classic report when the switch in Settings is on", async () => {
    localStorage.setItem("tracebright.reportView", "classic");
    renderRun(liveReadyView());
    expect(await screen.findByRole("complementary", { name: "Light table" }, { timeout: 5000 })).toBeInTheDocument();
    expect(screen.queryByRole("main", { name: "The report" })).toBeNull();
  });
});
