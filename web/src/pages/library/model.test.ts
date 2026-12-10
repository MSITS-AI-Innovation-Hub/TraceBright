// The Library's arithmetic on the live library's shape (237 sources: tests/fixtures is only titles and counts) and
// on a few made-up sources.
import { describe, expect, it } from "vitest";
import type { Library, LibrarySource } from "../../api/types";
import live from "../../test/fixtures/library-live.json";
import { libraryFacts } from "../methodology/facts";
import { choices, firstSections, groupsOf, matches, nameSources, NO_FILTERS, rowsOf, shown } from "./model";

const library = live as Library;
const rows = rowsOf(library);
const row = (id: string) => rows.find((r) => r.source.source_id === id)!;

const source = (source_id: string, title: string, more: Partial<LibrarySource> = {}): LibrarySource => ({
  source_id,
  title,
  url: "https://www.ecfr.gov/x",
  retrieved: "2026-11-26",
  status: "in_force",
  status_note: "",
  kind: "law",
  jurisdiction: "federal",
  official: true,
  covers: "",
  section_count: 1,
  ...more,
});

describe("the figures, counted from the route", () => {
  it("adds up the live library's shape: every source once, by origin and by standing", () => {
    const facts = libraryFacts(library);
    const sections = library.sources.reduce((n, s) => n + s.section_count, 0);
    expect([facts.sources, facts.sections]).toEqual([library.sources.length, sections]);
    expect([facts.sources, facts.sections]).toEqual([237, 6484]);
    expect(facts.origins.map((o) => `${o.label} ${o.sources}`)).toEqual(["Federal 130", "Mississippi 92", "MDRS 15"]);
    expect(facts.origins.reduce((n, o) => n + o.sections, 0)).toBe(sections);
    expect(facts.standings.map((s) => `${s.status} ${s.n}`)).toEqual(["in_force 188", "unknown 32", "old_edition 11", "proposed 2", "repealed 2", "synthetic 2"]);
    expect(facts.standings.reduce((n, s) => n + s.n, 0)).toBe(facts.sources);
    // The Methodology page's coarser line is the same count.
    expect(facts.status.map((s) => `${s.label} ${s.n}`)).toEqual(["In force 188", "Not confirmed 32", "Older edition 11", "Other 6"]);
  });
});

describe("a source's short name", () => {
  it("is the citation, with the rest of the title for the quieter line", () => {
    expect(row("34-cfr-361")).toMatchObject({ name: "34 CFR Part 361", rest: "The State Vocational Rehabilitation Services Program" });
    expect(row("ms-admin-code-32-21").name).toBe("Miss. Admin. Code, Title 32, Part 21");
    expect(row("ms-admin-code-32-21").rest).toMatch(/^Vocational Rehabilitation Policy and Resource Guide/);
    expect(row("ms-code-25-65").name).toBe("Miss. Code Ann., Title 25, Chapter 65");
    expect(row("ms-code-25-65").rest).toMatch(/^Mississippi Internal Audit Act/);
  });

  it("names a title in a series by what sets it apart, after the series' short name", () => {
    expect(row("dfa-maapp-19-20-80").name).toBe("MAAPP, 19.20.80 - Travel Card");
    expect(row("dfa-maapp-19-20-80").rest).toMatch(/^Mississippi Department of Finance and Administration \(DFA\)/);
    expect(row("poms-di-39569").name).toBe("POMS, DI 39569.000 Program Integrity");
    expect(row("gao-green-book-2025-09").name).toBe("Green Book, Glossary");
    expect(row("29-usc-ch16-subch-vi").name).toBe("Rehabilitation Act of 1973, Subchapter VI");
    expect(row("peer-report-721-disability-determination-services-mdrs-2025").name).toBe("PEER, Report #721");
  });

  it("keeps a short title whole and never empties a name", () => {
    expect(row("procedure-template")).toMatchObject({ name: "Procedure Template", rest: "" });
    for (const r of rows) {
      expect(r.name.trim().length, r.source.source_id).toBeGreaterThan(3);
      expect(r.name.length, r.source.source_id).toBeLessThanOrEqual(r.source.title.length);
    }
  });

  it("names a title outside any series the same way in a library of one", () => {
    const one = source("a", "34 CFR Part 361, The State Vocational Rehabilitation Services Program");
    expect(nameSources([one]).get("a")).toEqual(nameSources(library.sources).get("34-cfr-361"));
    // A first part of a few words without a number says too little alone.
    expect(nameSources([source("b", "Medicaid Program; Ensuring Access to Medicaid Services, final rule")]).get("b")!.name).toBe("Medicaid Program; Ensuring Access to Medicaid Services");
  });
});

describe("the search", () => {
  const find = (query: string) => shown(rows, { ...NO_FILTERS, query }).map((r) => r.source.source_id);

  it("finds a source by name, by its title's words, by citation and by id", () => {
    expect(find("internal audit act")).toContain("ms-code-25-65");
    expect(find("Miss. Admin. Code, Title 32, Part 21")).toEqual(["ms-admin-code-32-21"]);
    expect(find("Title 32, Part 21")).toEqual(["ms-admin-code-32-21"]);
    expect(find("ms-admin-code-32-21")).toEqual(["ms-admin-code-32-21"]);
    expect(find("travel card")).toEqual(["dfa-maapp-19-20-80"]);
  });

  it("finds a section's source from the section's number", () => {
    // and every source that cites it: the final interpretation of 34 CFR Part 361 too.
    expect(find("34 CFR 361.45")).toEqual(["34-cfr-361", "fr-2022-05940"]);
    expect(find("25-65-3")).toEqual(["ms-code-25-65"]);
  });

  it("asks every word to be there, and finds nothing for nonsense", () => {
    expect(find("zzzz")).toEqual([]);
    expect(find("travel zzzz")).toEqual([]);
    expect(find("")).toHaveLength(237);
  });

  it("matches without minding capitals or extra spaces", () => {
    const r = rowsOf({ sources: [source("x", "Single Audit Act, codified at 31 U.S.C. Chapter 75")], gaps: [] })[0];
    expect(matches(r, "  SINGLE   audit ")).toBe(true);
  });
});

describe("the filters and their counts", () => {
  it("narrows by origin and standing together", () => {
    const list = shown(rows, { query: "", origin: "mississippi", standing: "old_edition" });
    expect(list.length).toBeGreaterThan(0);
    expect(list.every((r) => r.source.jurisdiction === "mississippi" && r.source.status === "old_edition")).toBe(true);
  });

  it("counts each choice with the words typed and the other filter, so a choice says what it will show", () => {
    const f = { query: "audit", origin: null, standing: "in_force" as const };
    const c = choices(rows, f);
    for (const [origin, n] of c.origin) expect(shown(rows, { ...f, origin: origin as never })).toHaveLength(n);
    expect(c.anyOrigin).toBe(shown(rows, f).length);
    for (const [standing, n] of c.standing) expect(shown(rows, { ...f, standing: standing as never })).toHaveLength(n);
    expect(c.anyStanding).toBe(shown(rows, { ...f, standing: null }).length);
  });

  it("with nothing chosen, the counts are the figures at the top", () => {
    const c = choices(rows, NO_FILTERS);
    const facts = libraryFacts(library);
    expect(facts.origins.map((o) => c.origin.get(o.key))).toEqual(facts.origins.map((o) => o.sources));
    expect(facts.standings.map((s) => c.standing.get(s.status))).toEqual(facts.standings.map((s) => s.n));
  });
});

describe("the groups", () => {
  it("are Federal, Mississippi and MDRS, in that order, each by name with section numbers in order", () => {
    const groups = groupsOf(rows);
    expect(groups.map((g) => `${g.label} ${g.rows.length}`)).toEqual(["Federal 130", "Mississippi 92", "MDRS 15"]);
    const names = groups[0].rows.map((r) => r.name);
    expect(names.indexOf("34 CFR Part 75")).toBeLessThan(names.indexOf("34 CFR Part 361"));
    const maapp = groups[1].rows.map((r) => r.name).filter((n) => n.startsWith("MAAPP, Section"));
    expect(maapp[0]).toMatch(/^MAAPP, Section 1:/);
    expect(maapp[1]).toMatch(/^MAAPP, Section 2:/);
  });

  it("leave out an origin with nothing shown", () => {
    expect(groupsOf(shown(rows, { ...NO_FILTERS, query: "POMS" })).map((g) => g.label)).toEqual(["Federal"]);
  });
});

describe("a source's first sections", () => {
  it("reads the route's line of headings and the number left", () => {
    expect(firstSections("Purpose; Definitions; Records; and 46 more")).toEqual({ headings: ["Purpose", "Definitions", "Records"], more: 46 });
    expect(firstSections("Audit Rule")).toEqual({ headings: ["Audit Rule"], more: 0 });
    expect(firstSections("")).toEqual({ headings: [], more: 0 });
  });
});
