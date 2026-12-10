// The side menu and the addresses it leads to: the pages with the current one marked, Recents, Settings at the foot,
// and the rail it folds to, which starts folded on the working screens and open elsewhere, remembered on this computer.
import { act, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { menuOpen, rememberMenu } from "../lib/menu";
import { href, parseRoute } from "../lib/router";
import { renderWith, sampleClient } from "../test/render";

const menu = () => screen.getByRole("navigation", { name: "Main" });
/** Change the address as a link does, and wait for the page to follow it. */
const go = async (hash: string) =>
  act(async () => {
    window.location.hash = hash;
    await new Promise((done) => setTimeout(done, 20));
  });

describe("the addresses", () => {
  it("reads and writes the Procedures page and a Library source and section", () => {
    expect(parseRoute("#/procedures")).toEqual({ page: "procedures" });
    expect(parseRoute("#/library")).toEqual({ page: "library" });
    expect(parseRoute("#/library/34-cfr-361")).toEqual({ page: "library", source: "34-cfr-361" });
    expect(parseRoute("#/library/ms-admin-code-32-3/sp1-ch1-1.00")).toEqual({ page: "library", source: "ms-admin-code-32-3", section: "sp1-ch1-1.00" });
    expect(href({ page: "library", source: "crm-synthetic", section: "CRM 2.1" })).toBe("#/library/crm-synthetic/CRM%202.1");
    expect(parseRoute(href({ page: "library", source: "crm-synthetic", section: "CRM 2.1" }))).toEqual({ page: "library", source: "crm-synthetic", section: "CRM 2.1" });
  });
});

describe("the side menu", () => {
  it("lists the pages with the current one marked, the newest drafts as Recents with View all, and Settings at the foot", async () => {
    window.location.hash = "#/drafts";
    renderWith(<App />, sampleClient());
    const nav = menu();
    expect(within(nav).getByRole("link", { name: "TraceBright, home" })).toHaveAttribute("href", "#/");
    const pages = within(nav).getAllByRole("link").filter((a) => a.classList.contains("side-link"));
    expect(pages.map((a) => a.textContent)).toEqual(["Home", "Procedures", "Drafts", "Source library", "Lessons", "Methodology", "Settings"]);
    expect(within(nav).getByRole("link", { name: "Drafts" })).toHaveAttribute("aria-current", "page");
    const recents = within(nav).getByRole("group", { name: "Recents" });
    const links = await within(recents).findAllByRole("link");
    expect(links.at(-1)).toHaveTextContent("View all");
    expect(links.at(-1)).toHaveAttribute("href", "#/drafts");
    expect(links[0]).toHaveTextContent("Routine Case Review of OVR and OVRB Cases");
    expect(links[0]).toHaveAttribute("href", "#/runs/sample-new-procedure");
    expect(links.length).toBeLessThanOrEqual(6);
    await go("#/procedures");
    expect(within(menu()).getByRole("link", { name: "Procedures" })).toHaveAttribute("aria-current", "page");
    await go("#/check");
    expect(within(menu()).getByRole("link", { name: "Settings" })).toHaveAttribute("aria-current", "page");
  });

  it("folds to a rail and opens again, remembered for the other pages; the working screens start as the rail", async () => {
    window.location.hash = "#/";
    renderWith(<App />, sampleClient());
    const fold = screen.getByRole("button", { name: "Collapse the menu" });
    expect(fold).toHaveAttribute("aria-expanded", "true");
    await userEvent.click(fold);
    expect(menu()).toHaveClass("is-rail");
    expect(within(menu()).queryByRole("group", { name: "Recents" })).toBeNull();
    // On the rail each page keeps its name for the keyboard and screen readers.
    expect(within(menu()).getByRole("link", { name: "Source library" })).toBeInTheDocument();
    expect(menuOpen("pages")).toBe(false);
    await userEvent.click(screen.getByRole("button", { name: "Open the menu" }));
    expect(menu()).toHaveClass("is-open");
    expect(menuOpen("pages")).toBe(true);
    // A draft opens with the menu as the rail; opening it there is remembered for the working screens alone.
    await go("#/runs/sample-new-procedure");
    expect(menu()).toHaveClass("is-rail");
    await userEvent.click(screen.getByRole("button", { name: "Open the menu" }));
    expect(menuOpen("working")).toBe(true);
    await go("#/library");
    expect(menu()).toHaveClass("is-open");
  });

  it("starts open on the pages and as the rail on the working screens until a person chooses", () => {
    expect(menuOpen("pages")).toBe(true);
    expect(menuOpen("working")).toBe(false);
    rememberMenu("pages", false);
    rememberMenu("working", true);
    expect(menuOpen("pages")).toBe(false);
    expect(menuOpen("working")).toBe(true);
  });

  it("keeps a slim bar for a draft's state and actions on the working screens only", async () => {
    window.location.hash = "#/drafts";
    renderWith(<App />, sampleClient());
    expect(document.querySelector("header.bar")).toBeNull();
    await go("#/runs/sample-new-procedure");
    expect(document.querySelector("header.bar")).not.toBeNull();
    expect(await screen.findByRole("button", { name: /^Decide items/ }, { timeout: 4000 })).toBeInTheDocument();
  });

  it("offers the menu and the pages in the command menu", async () => {
    window.location.hash = "#/";
    renderWith(<App />, sampleClient());
    const { allCommands } = await import("../lib/commands");
    await vi.waitFor(() => expect(allCommands().map((c) => c.label)).toEqual(expect.arrayContaining(["Procedures", "Collapse the menu"])));
    await act(async () => allCommands().find((c) => c.label === "Collapse the menu")!.run());
    expect(menu()).toHaveClass("is-rail");
  });
});
