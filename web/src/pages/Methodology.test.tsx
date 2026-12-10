// Methodology: the default setup only, the library counted from GET /library, and only measured numbers, each
// with the drafts it rests on.
import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { Library, LibrarySource } from "../api/types";
import { renderWith } from "../test/render";
import { Methodology } from "./Methodology";
import { libraryFacts, MEASURED } from "./methodology/facts";

const source = (kind: LibrarySource["kind"], jurisdiction: LibrarySource["jurisdiction"], status: LibrarySource["status"], section_count: number): LibrarySource => ({
  source_id: `${kind}-${jurisdiction}-${status}-${section_count}`,
  title: "t",
  url: "",
  retrieved: "",
  status,
  status_note: "",
  kind,
  jurisdiction,
  official: true,
  covers: "",
  section_count,
});

describe("the library, counted", () => {
  it("groups by kind (most sections first), origin and status, and counts what is not confirmed", () => {
    const library: Library = {
      gaps: [],
      sources: [
        source("guidance", "federal", "in_force", 10),
        source("guidance", "mississippi", "unknown", 5),
        source("rule", "mississippi", "in_force", 30),
        source("law", "federal", "old_edition", 12),
        source("practice", "mdrs", "in_force", 4),
        source("template", "mdrs", "synthetic", 2),
        source("manual", "mdrs", "proposed", 3),
      ],
    };
    const facts = libraryFacts(library);
    expect([facts.sources, facts.sections, facts.unconfirmed]).toEqual([7, 66, 1]);
    expect(facts.kinds.map((k) => `${k.label} ${k.sources} ${k.sections}`)).toEqual([
      "Rules 1 30",
      "Guidance 2 15",
      "Laws 1 12",
      "Template and example manual 2 5",
      "MDRS working papers 1 4",
    ]);
    expect(facts.origin.map((o) => `${o.label} ${o.n}`)).toEqual(["Federal 2", "Mississippi 2", "MDRS 3"]);
    expect(facts.status.map((s) => `${s.label} ${s.n}`)).toEqual(["In force 3", "Not confirmed 1", "Older edition 1", "Other 2"]);
  });
});

describe("the Methodology page", () => {
  it("has its eight parts in order, with the steps' order as the code runs them", async () => {
    renderWith(<Methodology />);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Methodology");
    expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual([
      "From request to draft",
      "Found word for word",
      "The marks",
      "The library",
      "Two modes",
      "Measured",
      "What it runs on",
      "Limits",
    ]);
    const steps = screen.getByRole("img", { name: "From request to draft, in seven steps" });
    // The edit and claim check comes before the final check by code.
    expect(steps).toHaveAccessibleDescription(/5 Edit and claim check: .* 6 Check: code checks every quote and every number again\. 7 Ready/);
    expect(steps.querySelectorAll("text").length).toBeGreaterThan(40);
    expect(screen.getByRole("img", { name: "What TraceBright runs on" })).toHaveAccessibleDescription(/Amplify Hosting.*Lambda.*Bedrock AgentCore, all on AWS/);
  });

  it("counts the library from the server", async () => {
    renderWith(<Methodology />);
    const part = screen.getByRole("region", { name: "The library" });
    expect(await within(part).findByText("sources")).toBeInTheDocument();
    const table = within(part).getByRole("table", { name: "The library by kind of source" });
    expect(within(table).getAllByRole("rowheader").length).toBeGreaterThan(0);
    expect(part).toHaveTextContent(/By origin · /);
    expect(part).toHaveTextContent(/By status · In force \d+/);
  });

  it("names the models of the two modes by their short names and nothing about other providers", () => {
    renderWith(<Methodology />);
    const modes = screen.getByRole("region", { name: "Two modes" });
    expect(within(modes).getAllByRole("row").map((r) => r.textContent)).toEqual([
      "ProfessionalExpert",
      "PlansHaiku 5.5Sonnet 5.5",
      "Reads the sourcesHaiku 5.5Haiku 5.5",
      "WritesHaiku 5.5Sonnet 5.5",
      "Edits, checks claimsHaiku 5.5Sonnet 5.5",
      "ForEveryday useComplex procedures",
    ]);
    expect(document.body).not.toHaveTextContent(/OpenRouter|AWS models|4\.5|Opus|Settings/);
  });

  it("gives every measured figure with the drafts it rests on, and no verdict beyond them", () => {
    renderWith(<Methodology />);
    const measured = screen.getByRole("region", { name: "Measured" });
    for (const m of MEASURED) {
      const r = within(measured).getByRole("row", { name: new RegExp(`^${m.label}`) });
      expect(r).toHaveTextContent(m.professional[0]);
      expect(r).toHaveTextContent(m.expert[0]);
      if (m.label !== "Ended ready") expect(r).toHaveTextContent(/draft|request/);
    }
    expect(within(measured).getByRole("row", { name: /^Test drafts/ })).toHaveTextContent("1917 procedures, 2 test requests22 test requests");
    expect(measured).toHaveTextContent("Two Expert drafts are too few to compare the modes.");
    expect(measured).not.toHaveTextContent(/better|best|recommended/i);
  });
});
