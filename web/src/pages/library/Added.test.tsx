// Adding a document to the Source library: the dialog, the server's answer joining the list at once, the document
// opening like any source with its sections and words, the figures counting it, Remove asked once, the button gone
// where the server does not allow adding, and the old browser-only previews cleared. Against the sample backend,
// with the sample library and one shaped like the live one. The text is synthetic.
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";
import type { Transport } from "../../api/client";
import { forgetSampleAdded } from "../../api/sampleAdded";
import live from "../../test/fixtures/library-live.json";
import { renderWith, sampleClient } from "../../test/render";
import { forgetCache, PREFIX } from "../../lib/cache";
import { useRoute } from "../../lib/router";
import { Library } from "../Library";
import { fileProblem, titleFrom, USED } from "./Added";

function Routed() {
  const route = useRoute();
  return route.page === "library" ? <Library source={route.source ?? null} section={route.section ?? null} /> : <Library />;
}

const GUIDE = [
  "Monitors draw twelve closed cases at random from each district every quarter.",
  "The monitoring log is kept for three years after the quarter ends.",
].join("\n\n");

/** The sample backend (or the live-shaped library), noting every request, optionally changing the library answer. */
function recording(options: { liveShaped?: boolean; canAdd?: boolean } = {}) {
  const asked: { method: string; url: string; cache?: RequestCache }[] = [];
  const client = sampleClient((inner): Transport => async (url, init) => {
    asked.push({ method: init.method ?? "GET", url, cache: init.cache });
    if (url.endsWith("/library") && (init.method ?? "GET") === "GET" && (options.liveShaped || options.canAdd === false)) {
      const answer = await inner(url, init);
      const body = await answer.json();
      const sources = options.liveShaped ? [...live.sources, ...body.sources.filter((s: { source_id: string }) => s.source_id.startsWith("added-"))] : body.sources;
      return new Response(JSON.stringify({ ...body, sources, can_add: options.canAdd ?? true }), { status: 200 });
    }
    return inner(url, init);
  });
  return { client, asked };
}

const figures = () => screen.getByRole("group", { name: "The library in figures" });
const cells = (box: HTMLElement) => within(box).getAllByRole("definition").map((dd) => `${dd.textContent} ${dd.previousElementSibling?.textContent}`);
const table = () => screen.getByRole("table", { name: "Sources by origin" });
const dialog = () => screen.getByRole("dialog", { name: "Add document" });
const fileInput = () => screen.getByLabelText("File (.docx or .txt, up to 5 MB)");

function choose(name: string, text = GUIDE, size?: number) {
  const file = new File([text], name, { type: "text/plain" });
  if (size !== undefined) Object.defineProperty(file, "size", { value: size });
  fireEvent.change(fileInput(), { target: { files: [file] } });
}

async function openLibrary(options: { liveShaped?: boolean; canAdd?: boolean } = {}) {
  window.location.hash = "#/library";
  const made = recording(options);
  const shown = renderWith(<Routed />, made.client);
  await screen.findByRole("table", { name: "Sources by origin" });
  return { ...made, unmount: shown.unmount };
}

async function add(name = "district-monitoring-guide.txt") {
  await userEvent.click(screen.getByRole("button", { name: "Add document" }));
  choose(name);
  await userEvent.click(within(dialog()).getByRole("button", { name: "Add" }));
}

beforeEach(() => forgetSampleAdded());

describe("adding a document to the Source library", () => {
  it("offers Add document at the top right, a bordered button beside the one heading", async () => {
    await openLibrary();
    const button = screen.getByRole("button", { name: "Add document" });
    expect(button).toHaveClass("btn");
    expect(button).not.toHaveClass("btn-primary");
    expect(button.closest(".lb-head")).toContainElement(screen.getByRole("heading", { level: 1 }));
  });

  it("asks for a file and a title filled from its name, and says the AI models can search and quote its text", async () => {
    await openLibrary();
    await userEvent.click(screen.getByRole("button", { name: "Add document" }));
    expect(dialog()).toHaveAttribute("aria-modal", "true");
    expect(within(dialog()).getByRole("button", { name: "Choose file" })).toHaveFocus();
    expect(dialog()).toHaveAccessibleDescription(USED);
    const title = within(dialog()).getByRole("textbox", { name: "Title" });
    choose("district_monitoring_guide.txt", GUIDE, 1_200_000);
    expect(title).toHaveValue("District monitoring guide");
    expect(dialog()).toHaveTextContent("district_monitoring_guide.txt 1.2 MB");
    await userEvent.clear(title);
    await userEvent.type(title, "Monitoring guide, 2026");
    choose("another.txt");
    expect(title).toHaveValue("Monitoring guide, 2026");
    expect(within(dialog()).getAllByRole("button").map((b) => b.textContent)).toEqual(["Choose file", "Add", "Cancel"]);
  });

  it("refuses in plain words what it cannot take, before and after sending", async () => {
    const { asked } = await openLibrary();
    await userEvent.click(screen.getByRole("button", { name: "Add document" }));
    await userEvent.click(within(dialog()).getByRole("button", { name: "Add" }));
    expect(within(dialog()).getByRole("alert")).toHaveTextContent("Choose a file first.");
    choose("scan.pdf");
    expect(within(dialog()).getByRole("alert")).toHaveTextContent("TraceBright can add .docx and .txt files only.");
    choose("large.txt", GUIDE, 6_000_000);
    expect(within(dialog()).getByRole("alert")).toHaveTextContent("That file is larger than 5 MB.");
    expect(asked.filter((a) => a.method === "POST")).toEqual([]);
    // The server's own refusal, as it words it: a title already used.
    choose("guide.txt");
    await userEvent.clear(within(dialog()).getByRole("textbox", { name: "Title" }));
    await userEvent.type(within(dialog()).getByRole("textbox", { name: "Title" }), "Mississippi Code, Title 25, Chapter 65, Internal Audit Act");
    await userEvent.click(within(dialog()).getByRole("button", { name: "Add" }));
    expect(await within(dialog()).findByText("A source with that title is already in the library. Choose another title.")).toBeInTheDocument();
    expect(within(dialog()).getByRole("button", { name: "Add" })).not.toHaveAttribute("aria-busy");
  });

  it("closes on Cancel, on Escape and beside it, the focus back on the button, keeping Tab inside while open", async () => {
    await openLibrary();
    const button = screen.getByRole("button", { name: "Add document" });
    await userEvent.click(button);
    await userEvent.tab({ shift: true });
    expect(within(dialog()).getByRole("button", { name: "Cancel" })).toHaveFocus();
    await userEvent.tab();
    expect(within(dialog()).getByRole("button", { name: "Choose file" })).toHaveFocus();
    await userEvent.click(within(dialog()).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(button).toHaveFocus();
    await userEvent.click(button);
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    await userEvent.click(button);
    fireEvent.mouseDown(document.querySelector(".lb-scrim")!);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("adds it: the list and the figures count it at once, and it opens like any source with its sections and words", async () => {
    const { asked } = await openLibrary();
    expect(cells(figures()).slice(0, 5)).toEqual(["4 Sources", "96 Sections", "1 Federal", "2 Mississippi", "1 MDRS"]);
    await add();
    const panel = await screen.findByRole("region", { name: "District monitoring guide" });
    expect(window.location.hash).toMatch(/^#\/library\/added-district-monitoring-guide-[0-9a-f]{6}$/);
    expect(cells(figures()).slice(0, 5)).toEqual(["5 Sources", "97 Sections", "1 Federal", "2 Mississippi", "2 MDRS"]);
    expect(within(panel).getByText("In force")).toHaveClass("tag");
    expect(panel).toHaveTextContent(/Added by staff on \w{3} \d+, \d{4} from district-monitoring-guide\.txt/);
    expect(within(panel).getByText("Added by staff", { selector: ".tag" })).toBeInTheDocument();
    expect(panel).toHaveTextContent("OriginMDRS · Manual");
    const sections = await within(panel).findAllByRole("listitem");
    expect(sections.map((li) => li.textContent)).toEqual(["part 1 Monitors draw twelve closed cases at random from each district every quarter."]);
    await userEvent.click(within(sections[0]).getByRole("link"));
    const words = await within(panel).findByLabelText(/the stored words$/);
    expect(words).toHaveTextContent("Monitors draw twelve closed cases at random from each district every quarter.");
    expect(words).toHaveTextContent("The monitoring log is kept for three years after the quarter ends.");
    // Its row: under MDRS, in force, with the tag where an official page's link would be.
    const row = within(table()).getByRole("button", { name: "Open District monitoring guide" }).closest("tr")!;
    expect(row.closest("tbody")).toContainElement(within(table()).getByRole("button", { name: "MDRS" }));
    expect(within(row).getByText("Added by staff")).toHaveClass("tag");
    expect(within(row).getByText("In force")).toBeInTheDocument();
    // One POST, and the list asked for again from the server, not from what the browser kept.
    expect(asked.filter((a) => a.method === "POST").map((a) => a.url)).toEqual(["/library"]);
    expect(asked.filter((a) => a.url === "/library" && a.method === "GET").every((a) => a.cache === "no-cache")).toBe(true);
  });

  it("removes it after one confirmation, Keep keeps it, and the list and figures follow", async () => {
    await openLibrary();
    await add();
    const panel = await screen.findByRole("region", { name: "District monitoring guide" });
    await userEvent.click(within(panel).getByRole("button", { name: "Remove" }));
    const confirm = within(panel).getByRole("group", { name: "Confirm removal" });
    expect(confirm).toHaveTextContent("Remove it from the library? Drafts that quoted it keep its words.");
    await userEvent.click(within(confirm).getByRole("button", { name: "Keep" }));
    expect(within(panel).queryByRole("group", { name: "Confirm removal" })).toBeNull();
    await userEvent.click(within(panel).getByRole("button", { name: "Remove" }));
    await userEvent.click(within(within(panel).getByRole("group", { name: "Confirm removal" })).getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(screen.queryByRole("region", { name: "District monitoring guide" })).toBeNull());
    expect(window.location.hash).toBe("#/library");
    expect(screen.queryByRole("button", { name: "Open District monitoring guide" })).toBeNull();
    expect(cells(figures()).slice(0, 2)).toEqual(["4 Sources", "96 Sections"]);
    expect(screen.getByRole("button", { name: "Add document" })).toHaveFocus();
  });

  it("offers neither Add document nor Remove where the server does not allow adding", async () => {
    const first = await openLibrary();
    await add();
    await screen.findByRole("region", { name: "District monitoring guide" });
    first.unmount();
    forgetCache();
    await openLibrary({ canAdd: false });
    // What this computer kept is shown first; the server's answer then takes the button away.
    await waitFor(() => expect(screen.queryByRole("button", { name: "Add document" })).toBeNull());
    await userEvent.click(screen.getByRole("button", { name: "Open District monitoring guide" }));
    const panel = await screen.findByRole("region", { name: "District monitoring guide" });
    expect(within(panel).queryByRole("button", { name: "Remove" })).toBeNull();
  });

  it("counts it with the live library: 238 sources once it is added", async () => {
    await openLibrary({ liveShaped: true });
    expect(cells(figures()).slice(0, 2)).toEqual(["237 Sources", "6,484 Sections"]);
    await add();
    await screen.findByRole("region", { name: "District monitoring guide" });
    await waitFor(() => expect(cells(figures()).slice(0, 2)).toEqual(["238 Sources", "6,485 Sections"]));
    expect(within(table()).getAllByRole("button", { name: /^Open / })).toHaveLength(238);
  });

  it("clears what the page once kept as a browser-only preview", async () => {
    localStorage.setItem(`${PREFIX}abc.previews`, `1\n[{"id":"preview-1"}]`);
    localStorage.setItem(`${PREFIX}abc.library`, "1\n{}");
    await openLibrary();
    expect(localStorage.getItem(`${PREFIX}abc.previews`)).toBeNull();
    expect(localStorage.getItem(`${PREFIX}abc.library`)).not.toBeNull();
  });

  it("checks a file and makes a title from its name", () => {
    expect(fileProblem({ name: "scan.pdf", size: 10 })).toBe("TraceBright can add .docx and .txt files only.");
    expect(fileProblem({ name: "big.DOCX", size: 5 * 1024 * 1024 + 1 })).toBe("That file is larger than 5 MB.");
    expect(fileProblem({ name: "empty.txt", size: 0 })).toBe("That file is empty.");
    expect(fileProblem({ name: "notes.TXT", size: 5 * 1024 * 1024 })).toBeNull();
    expect(titleFrom("case_review_checklist.docx")).toBe("Case review checklist");
    expect(titleFrom("case-review-checklist.txt")).toBe("Case review checklist");
    expect(titleFrom("Self-assessment guide v2.docx")).toBe("Self-assessment guide v2");
  });
});
