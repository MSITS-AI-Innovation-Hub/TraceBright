// Help on open items: look for a source, and use the source's words. Staff decide; the server's check marks.
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi, beforeEach } from "vitest";
import type { Client, Transport } from "../api/client";
import { readyView, renderRun, sampleClient, sampleDraft } from "../test/render";

// The classic report, chosen in Settings, is what these tests are about.
beforeEach(() => localStorage.setItem("tracebright.reportView", "classic"));

const blockEl = (id: string) => document.getElementById(`block-${id}`)!;
const light = () => screen.getByRole("complementary", { name: "Light table" });

async function open(client: Client = sampleClient()) {
  renderRun(readyView(sampleDraft()), client);
  await screen.findByRole("complementary", { name: "Light table" }, { timeout: 5000 });
}

async function pass(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

describe("look for a source", () => {
  afterEach(() => vi.useRealTimers());

  it("shows honest progress, then suggestions with their quotes lit, and adds one that only the server's check marks", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const saved: unknown[] = [];
    const client = sampleClient((inner): Transport => async (url, init) => {
      if (init.method === "PUT") saved.push(JSON.parse(String(init.body)));
      return inner(url, init);
    });
    await open(client);
    await user.click(blockEl("7.p1"));
    await user.click(within(light()).getByRole("button", { name: "Look for a source" }));
    expect(within(light()).getByRole("status")).toHaveTextContent("Looking through the library for a source");
    expect(within(light()).getByRole("status")).toHaveTextContent("This takes about 10 to 20 seconds.");
    await pass(12_500);
    const found = within(light()).getByRole("region", { name: "Sources that could support this part" });
    expect(found).toHaveTextContent("Read 23 sections of the library, with Claude Sonnet 4.6.");
    const first = within(found).getAllByRole("listitem")[0];
    expect(first.querySelector("mark.lit")).not.toBeNull();
    expect(first).toHaveTextContent(/It speaks of/);
    await user.click(within(first).getByRole("button", { name: "Add this source" }));
    // Not shown as found until the server's check says so.
    const added = within(blockEl("7.p1")).getByRole("button", { name: /^Citation, .*, being checked$/ });
    expect(added).toHaveTextContent("checking…");
    expect(within(blockEl("7.p1")).queryByRole("button", { name: /found word for word$/ })).toBeNull();
    await pass(1500);
    await waitFor(() => expect(within(blockEl("7.p1")).getByRole("button", { name: /^Citation, .*, found word for word$/ })).toBeInTheDocument());
    expect(within(blockEl("7.p1")).getByRole("note", { name: "Edited by staff · re-checked" })).toBeInTheDocument();
    expect(saved).toHaveLength(1);
  });

  it("says calmly when no stored source supports a part", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await open();
    await user.click(blockEl("7.2"));
    await user.click(within(light()).getByRole("button", { name: "Look for a source" }));
    await pass(12_500);
    expect(within(light()).getByText("No stored source supports this step. It stays marked for staff.")).toBeInTheDocument();
  });

  it("is offered on an open item that says a source is missing, in the decide card", async () => {
    await open();
    await userEvent.click(within(document.getElementById("flag-flag-4")!).getByRole("button", { name: "Decide" }));
    const decide = within(light()).getByRole("region", { name: /Decide/ });
    expect(decide).toHaveTextContent("No authority found");
    expect(within(decide).getByRole("button", { name: "Look for a source" })).toBeInTheDocument();
  });

  it("is not offered on a finalized draft", async () => {
    const draft = sampleDraft();
    draft.state = "finalized";
    renderRun(readyView(draft));
    await screen.findByRole("complementary", { name: "Light table" }, { timeout: 5000 });
    await userEvent.click(blockEl("7.p1"));
    expect(screen.queryByRole("button", { name: "Look for a source" })).toBeNull();
  });
});

describe("use the source's words", () => {
  it("replaces a quote that was not found with the closest words, lets the check decide, and can put the earlier quote back", async () => {
    await open();
    await userEvent.click(within(blockEl("7.6")).getByRole("button", { name: /needs review/ }));
    await userEvent.click(await within(light()).findByRole("button", { name: "Use the source’s words" }));
    expect(within(light()).getByRole("heading", { name: "Being checked" })).toBeInTheDocument();
    const tick = within(blockEl("7.6")).getByRole("button", { name: /34 CFR 361.45\(d\)\(5\)/ });
    expect(tick).toHaveAccessibleName(/being checked$/);
    await waitFor(() => expect(within(blockEl("7.6")).getByRole("button", { name: /34 CFR 361.45\(d\)\(5\), found word for word$/ })).toBeInTheDocument(), { timeout: 2500 });
    expect(within(light()).getByText("You replaced the quote with the source’s words.")).toBeInTheDocument();
    await userEvent.click(within(light()).getByRole("button", { name: "Put the earlier quote back" }));
    expect(within(blockEl("7.6")).getByRole("button", { name: /34 CFR 361.45\(d\)\(5\), needs review, not found/ })).toBeInTheDocument();
    expect(within(blockEl("7.6")).queryByRole("note", { name: /Edited by staff/ })).toBeNull();
  });

  it("is offered beside the comparison in the decide card", async () => {
    await open();
    await userEvent.click(screen.getByRole("button", { name: /Decide items/ }));
    const decide = within(light()).getByRole("region", { name: /Decide/ });
    await userEvent.click(await within(decide).findByRole("button", { name: "Use the source’s words" }));
    expect(decide).toHaveTextContent("The quote was changed and is being checked.");
  });
});
