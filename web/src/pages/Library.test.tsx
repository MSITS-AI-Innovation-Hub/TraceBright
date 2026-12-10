// The Library page: the figures at the top, the sources by origin with the search and two filters, a source opened
// beside the list with its sections and the words of the one chosen, and the limits at the foot. With the sample
// library and with one shaped like the live one.
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import type { Transport } from "../api/client";
import type { Library as LibraryData } from "../api/types";
import live from "../test/fixtures/library-live.json";
import { renderWith, sampleClient } from "../test/render";
import { useRoute } from "../lib/router";
import { Library } from "./Library";
import { sectionMatches } from "./library/SourcePanel";

/** The Library as the page shows it: the source and section open come from the address. */
function Routed() {
  const route = useRoute();
  return route.page === "library" ? <Library source={route.source ?? null} section={route.section ?? null} /> : <Library />;
}
import { Methodology } from "./Methodology";
import { libraryFacts } from "./methodology/facts";

const liveClient = () =>
  sampleClient((inner): Transport => async (url, init) => (url.endsWith("/library") ? new Response(JSON.stringify(live), { status: 200 }) : inner(url, init)));

const figures = () => screen.getByRole("group", { name: "The library in figures" });
/** "237 Sources": each figure with its label, as the band reads. */
const cells = (box: HTMLElement) => within(box).getAllByRole("definition").map((dd) => `${dd.textContent} ${dd.previousElementSibling?.textContent}`);
const table = () => screen.getByRole("table", { name: "Sources by origin" });
const rowOf = (name: string) => screen.getByText(name, { selector: ".lb-name" }).closest("tr")!;
const search = () => screen.getByRole("searchbox", { name: "Find a source" });
/** The count of results, in the search bar. */
const count = () => within(screen.getByRole("search")).getByRole("status");

describe("the Library, with the sample library", () => {
  it("reads top to bottom: one heading, the figures, the sources, the limits, and nothing else", async () => {
    const { container } = renderWith(<Library />);
    await screen.findByRole("group", { name: "The library in figures" });
    expect(screen.getAllByRole("heading", { level: 1 }).map((h) => h.textContent)).toEqual(["Source library"]);
    expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual(["Sources", "Limits"]);
    const order = [figures(), screen.getByRole("search"), table(), screen.getByRole("region", { name: "Limits" })];
    for (let i = 1; i < order.length; i++) expect(order[i - 1].compareDocumentPosition(order[i]) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(container.querySelectorAll("p.lede, .page-head")).toHaveLength(0);
    // Unfiltered, the count of results is not said twice: the figures say it.
    expect(count()).toHaveTextContent(/^$/);
  });

  it("counts the figures from the route: in all, by origin, by standing, each standing with its mark", async () => {
    renderWith(<Library />);
    await screen.findByRole("group", { name: "The library in figures" });
    expect(cells(figures())).toEqual(["4 Sources", "96 Sections", "1 Federal", "2 Mississippi", "1 MDRS", "1 In force", "1 Status not confirmed", "1 Older edition", "1 Synthetic example"]);
    expect(within(figures()).getByText("Older edition").querySelector("svg")).not.toBeNull();
  });

  it("lists the sources by origin, each row a name, the title's rest, a standing tag, sections, date, link and Open", async () => {
    renderWith(<Library />);
    await screen.findByRole("table", { name: "Sources by origin" });
    expect(Array.from(table().querySelectorAll("thead th")).map((h) => h.textContent)).toEqual(["Source", "Standing", "Sections", "Retrieved", "Official page", "Open"]);
    expect(within(table()).getAllByRole("button", { expanded: true }).map((b) => b.textContent)).toEqual(["Federal", "Mississippi", "MDRS"]);
    const row = rowOf("Mississippi Code, Title 25, Chapter 65");
    expect(row).toHaveTextContent("Internal Audit Act");
    expect(within(row).getByText("Older edition")).toHaveClass("tag");
    expect(row).toHaveTextContent("12");
    expect(row).toHaveTextContent("Nov 26, 2026");
    expect(within(row).getByRole("link", { name: /^Official page/ })).toHaveAttribute("target", "_blank");
    expect(within(row).getByRole("button", { name: "Open Mississippi Code, Title 25, Chapter 65, Internal Audit Act" })).toBeInTheDocument();
    // The whole title on hover.
    expect(row.querySelector(".lb-src")).toHaveAttribute("title", "Mississippi Code, Title 25, Chapter 65, Internal Audit Act");
    // The synthetic example has no official page.
    expect(within(rowOf("Program Evaluation OVR/OVRB Case Review Manual")).queryByRole("link")).toBeNull();
  });

  it("finds as words are typed, says how many of how many, and clears", async () => {
    renderWith(<Library />);
    await screen.findByRole("table", { name: "Sources by origin" });
    await userEvent.type(search(), "internal audit");
    expect(count()).toHaveTextContent("1 of 4");
    expect(within(table()).getAllByRole("button", { name: /^Open / })).toHaveLength(1);
    expect(within(table()).getByRole("button", { expanded: true })).toHaveTextContent("Mississippi1");
    await userEvent.clear(search());
    await userEvent.type(search(), "zzzz");
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.getByText("No source matches. Try fewer words, or clear the filters.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Clear" }));
    expect(search()).toHaveValue("");
    expect(within(table()).getAllByRole("button", { name: /^Open / })).toHaveLength(4);
  });

  it("filters by origin and by standing from menus that give each choice's count", async () => {
    renderWith(<Library />);
    await screen.findByRole("table", { name: "Sources by origin" });
    await userEvent.click(screen.getByRole("button", { name: "Standing: All" }));
    const menu = screen.getByRole("menu", { name: "Standing" });
    expect(within(menu).getAllByRole("menuitemradio").map((i) => i.textContent)).toEqual(["All4", "In force1", "Status not confirmed1", "Older edition1", "Synthetic example1"]);
    await userEvent.click(within(menu).getByRole("menuitemradio", { name: /Status not confirmed/ }));
    expect(screen.getByRole("button", { name: "Standing: Status not confirmed" })).toHaveFocus();
    expect(within(table()).getAllByRole("button", { name: /^Open / }).map((b) => b.getAttribute("aria-label"))).toEqual(["Open Miss. Admin. Code, Title 32, Part 21, VR Policy and Resource Guide"]);
    await userEvent.click(screen.getByRole("button", { name: "Origin: All" }));
    expect(within(screen.getByRole("menu", { name: "Origin" })).getAllByRole("menuitemradio").map((i) => i.textContent)).toEqual(["All1", "Federal0", "Mississippi1", "MDRS0"]);
    await userEvent.click(screen.getByRole("menuitemradio", { name: /Federal/ }));
    expect(screen.getByText("No source matches. Try fewer words, or clear the filters.")).toBeInTheDocument();
    expect(count()).toHaveTextContent("0 of 4");
  });

  it("folds a group away and back", async () => {
    renderWith(<Library />);
    await screen.findByRole("table", { name: "Sources by origin" });
    const group = within(table()).getByRole("button", { name: "Mississippi" });
    await userEvent.click(group);
    expect(group).toHaveAttribute("aria-expanded", "false");
    expect(group).toHaveTextContent("Mississippi2");
    expect(screen.queryByText("Mississippi Code, Title 25, Chapter 65")).toBeNull();
    await userEvent.click(group);
    expect(screen.getByText("Mississippi Code, Title 25, Chapter 65")).toBeInTheDocument();
  });

  it("opens a source beside the list: its name, title, standing and why, origin, date, where from, and its sections in order", async () => {
    window.location.hash = "#/library";
    renderWith(<Routed />);
    await screen.findByRole("table", { name: "Sources by origin" });
    const open = screen.getByRole("button", { name: /^Open Mississippi Code, Title 25/ });
    await userEvent.click(open);
    expect(window.location.hash).toBe("#/library/ms-code-25-65");
    const panel = await screen.findByRole("region", { name: "Mississippi Code, Title 25, Chapter 65" });
    expect(within(panel).getByRole("heading", { level: 2 })).toHaveFocus();
    expect(open).toHaveAttribute("aria-expanded", "true");
    expect(panel).toHaveTextContent("Mississippi Code, Title 25, Chapter 65, Internal Audit Act");
    expect(within(panel).getByText("Older edition")).toBeInTheDocument();
    expect(panel).toHaveTextContent(/2013 edition of the Mississippi Code/);
    expect(panel).toHaveTextContent("OriginMississippi · Law");
    expect(panel).toHaveTextContent("RetrievedNov 26, 2026");
    expect(within(panel).getByRole("link", { name: /^Official page/ })).toBeInTheDocument();
    const sections = within(panel).getByRole("region", { name: "Sections 12" });
    const items = await within(sections).findAllByRole("listitem");
    expect(items).toHaveLength(12);
    // In their own order (25-65-3 before 25-65-11), each its number and, where stored, its heading; never its text.
    expect(items.slice(0, 6).map((li) => li.textContent)).toEqual(["25-65-1", "25-65-3 Purpose and application", "25-65-5", "25-65-7", "25-65-9 Internal audit of directors and staff", "25-65-11"]);
    expect(within(items[1]).getByRole("link")).toHaveAttribute("href", "#/library/ms-code-25-65/25-65-3");
    // A list this short has no search.
    expect(within(panel).queryByRole("searchbox")).toBeNull();
    await userEvent.keyboard("{Escape}");
    expect(window.location.hash).toBe("#/library");
    await waitFor(() => expect(screen.queryByRole("region", { name: "Mississippi Code, Title 25, Chapter 65" })).toBeNull());
    expect(open).toHaveFocus();
  });

  it("shows a section's stored words beside its list, which stays where it is; Escape closes the section, then the source", async () => {
    window.location.hash = "#/library/ms-code-25-65";
    renderWith(<Routed />);
    const panel = await screen.findByRole("region", { name: "Mississippi Code, Title 25, Chapter 65" });
    const link = await within(panel).findByRole("link", { name: "25-65-3 Purpose and application" });
    await userEvent.click(link);
    expect(window.location.hash).toBe("#/library/ms-code-25-65/25-65-3");
    const words = await within(panel).findByRole("region", { name: "Mississippi Code § 25-65-3" });
    expect(within(words).getByText("Purpose and application")).toBeInTheDocument();
    expect(await within(words).findByLabelText("Mississippi Code § 25-65-3, the stored words")).toHaveTextContent(/The purpose of this chapter/);
    // The list is the same list, the chosen section marked in it.
    expect(within(panel).getByRole("link", { name: "25-65-3 Purpose and application" })).toBe(link);
    expect(link).toHaveAttribute("aria-current", "true");
    await userEvent.click(within(panel).getByRole("link", { name: "25-65-9 Internal audit of directors and staff" }));
    await within(panel).findByRole("region", { name: "Mississippi Code § 25-65-9" });
    await userEvent.keyboard("{Escape}");
    expect(window.location.hash).toBe("#/library/ms-code-25-65");
    await waitFor(() => expect(within(panel).queryByRole("region", { name: /§ 25-65-9/ })).toBeNull());
    await userEvent.keyboard("{Escape}");
    expect(window.location.hash).toBe("#/library");
  });

  it("opens from its address on a source and a section, says plainly when a section's words are not kept, and searches a long list", async () => {
    window.location.hash = "#/library/34-cfr-361/361.47";
    renderWith(<Routed />);
    const panel = await screen.findByRole("region", { name: "34 CFR Part 361" });
    await within(panel).findByRole("region", { name: "34 CFR 361.47" });
    const find = await within(panel).findByRole("searchbox", { name: "Find a section of 34 CFR Part 361" });
    expect(within(panel).getAllByRole("listitem")).toHaveLength(49);
    await userEvent.type(find, "361.4");
    expect(within(panel).getAllByRole("listitem").map((li) => li.textContent)).toEqual(["361.4", "361.40", "361.41", "361.42 Assessment for determining eligibility and priority for services", "361.43", "361.44", "361.45", "361.46", "361.47 Record of services", "361.48", "361.49"].map((t) => expect.stringContaining(t)));
    await userEvent.clear(find);
    await userEvent.type(find, "record services");
    expect(within(panel).getAllByRole("listitem").map((li) => li.textContent?.slice(0, 30))).toEqual(["361.47 Record of services", "361.56 Requirements for closin"]);
    await act(async () => {
      window.location.hash = "#/library/34-cfr-361/361.1";
    });
    expect(await within(panel).findByText("Sample mode keeps the words of only some sections, and not this one.")).toBeInTheDocument();
  });

  it("finds a section by its number or any of its words", () => {
    const item = { label: "Rule 1.00", heading: "MDRS Mission Statement" };
    expect(sectionMatches(item, "1.00")).toBe(true);
    expect(sectionMatches(item, "mission rule")).toBe(true);
    expect(sectionMatches(item, "vision")).toBe(false);
  });

  it("opens another source in place, and clicking a row opens it too", async () => {
    window.location.hash = "#/library";
    renderWith(<Routed />);
    await screen.findByRole("table", { name: "Sources by origin" });
    await userEvent.click(screen.getByRole("button", { name: /^Open 34 CFR Part 361/ }));
    await userEvent.click(screen.getByText("Program Evaluation OVR/OVRB Case Review Manual"));
    const panel = await screen.findByRole("region", { name: "Program Evaluation OVR/OVRB Case Review Manual" });
    expect(screen.queryByRole("region", { name: "34 CFR Part 361" })).toBeNull();
    expect(panel).toHaveTextContent("FromMade for the prototype");
    // A synthetic source has no official page; its sections are its only links.
    await within(panel).findAllByRole("listitem");
    expect(within(panel).getAllByRole("link").every((a) => a.getAttribute("href")?.startsWith("#/library/crm-synthetic/"))).toBe(true);
    await userEvent.click(within(panel).getByRole("button", { name: "Close" }));
    await waitFor(() => expect(panel).not.toBeInTheDocument());
  });

  it("ends with the limits: what is not held, each topic and its reason, then the standing limits in short lines", async () => {
    renderWith(<Library />);
    const limits = await screen.findByRole("region", { name: "Limits" });
    const notHeld = within(limits).getAllByRole("term").slice(0, 4).map((t) => t.textContent);
    expect(notHeld).toEqual(["Mississippi Code", "IIA standards full text", "Which VR manual is in force", "Internal MDRS manuals"]);
    expect(limits).toHaveTextContent("The three chapters held are the 2013 edition.");
    expect(limits).toHaveTextContent("Status not confirmedOlder editionMay not be the current law.");
    expect(limits).toHaveTextContent("Synthetic exampleMade up for the prototype.");
    expect(limits).toHaveTextContent("Before relying on a citationStaff confirm the current wording.");
  });

  it("says when the library cannot be loaded, and tries again", async () => {
    let fail = true;
    const client = sampleClient((inner): Transport => async (url, init) => (url.endsWith("/library") && fail ? new Response(JSON.stringify({ message: "The server could not be reached." }), { status: 500 }) : inner(url, init)));
    renderWith(<Library />, client);
    await screen.findByText(/The library could not be loaded/);
    fail = false;
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    await screen.findByRole("group", { name: "The library in figures" });
  });
});

describe("the Library, with a library shaped like the live one", () => {
  it("shows the live library's figures, every one counted from the route", async () => {
    renderWith(<Library />, liveClient());
    await screen.findByRole("group", { name: "The library in figures" });
    const facts = libraryFacts(live as LibraryData);
    expect(cells(figures())).toEqual([
      `${facts.sources.toLocaleString("en-US")} Sources`,
      `${facts.sections.toLocaleString("en-US")} Sections`,
      ...facts.origins.map((o) => `${o.sources} ${o.label}`),
      ...facts.standings.map((s) => `${s.n} ${{ in_force: "In force", unknown: "Status not confirmed", old_edition: "Older edition", proposed: "Proposed", repealed: "Repealed", synthetic: "Synthetic example" }[s.status]}`),
    ]);
    expect(cells(figures()).slice(0, 5)).toEqual(["237 Sources", "6,484 Sections", "130 Federal", "92 Mississippi", "15 MDRS"]);
    expect(within(table()).getAllByRole("button", { name: /^Open / })).toHaveLength(237);
  });

  it("agrees with the Methodology page on the same library", async () => {
    const client = liveClient();
    const { unmount } = renderWith(<Methodology />, client);
    const part = await screen.findByRole("region", { name: "The library" });
    await waitFor(() => expect(part).toHaveTextContent("6,484"));
    const method = Array.from(part.querySelectorAll(".m-figs b")).map((b) => b.textContent);
    unmount();
    renderWith(<Library />, client);
    await screen.findByRole("group", { name: "The library in figures" });
    expect(cells(figures()).slice(0, 2).map((c) => c.split(" ")[0])).toEqual(method);
  });

  it("finds a source from a citation to one of its sections, and by id", async () => {
    renderWith(<Library />, liveClient());
    await screen.findByRole("table", { name: "Sources by origin" });
    await userEvent.type(search(), "Miss. Code Ann. 25-65-3");
    expect(within(table()).getAllByRole("button", { name: /^Open / }).map((b) => b.getAttribute("aria-label"))).toEqual([expect.stringMatching(/^Open Mississippi Code of 1972 Annotated, Title 25, Chapter 65/)]);
    expect(screen.getByText("Miss. Code Ann., Title 25, Chapter 65")).toBeInTheDocument();
    await userEvent.clear(search());
    await userEvent.type(search(), "poms-di-39569");
    expect(count()).toHaveTextContent("1 of 237");
    expect(screen.getByText("POMS, DI 39569.000 Program Integrity")).toBeInTheDocument();
  });

  it("lists every gap the route gives under Limits, and the standings it holds", async () => {
    renderWith(<Library />, liveClient());
    const limits = await screen.findByRole("region", { name: "Limits" });
    for (const g of (live as LibraryData).gaps) expect(limits).toHaveTextContent(`${g.topic}${g.text}`);
    expect(limits).toHaveTextContent("Status not confirmedOlder editionProposedRepealedMay not be the current law.");
  });
});
