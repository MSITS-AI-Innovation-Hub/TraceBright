import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { binCells, Strips, type StripRow } from "./Strips";

const row = (count: number, read: number[], found: [number, string | undefined][]): StripRow => ({
  id: `s${count}`,
  title: `Source with ${count} sections`,
  status: "in_force",
  count,
  read: new Set(read),
  found: new Map(found),
  counts: { read: read.length, quoted: found.length },
});

describe("library strips", () => {
  it("draws one cell per section when they fit", () => {
    const cells = binCells(row(12, [1, 4], [[4, "a#4"]]), 360);
    expect(cells).toHaveLength(12);
    expect(cells.map((c) => c.state)).toEqual(["", "is-read", "", "", "is-found", "", "", "", "", "", "", ""]);
  });

  it("knows a read section's ref when the run gives it, for its title", () => {
    const cells = binCells({ ...row(12, [1, 4], [[4, "a#4"]]), readRefs: new Map([[1, "a#1"]]) }, 360);
    expect(cells[1]).toMatchObject({ state: "is-read", readRef: "a#1" });
    expect(cells[4]).toMatchObject({ state: "is-found", ref: "a#4" });
  });

  it("bins a source with hundreds of sections so the strip never overflows, keeping what was found", () => {
    const cells = binCells(row(640, [3, 200, 639], [[201, "a#201"], [638, "a#638"]]), 360);
    expect(cells.length).toBeLessThanOrEqual(Math.floor((360 + 2) / 6));
    expect(cells.filter((c) => c.state === "is-found").map((c) => c.ref)).toEqual(["a#201", "a#638"]);
    expect(cells.filter((c) => c.state === "is-read")).toHaveLength(1);
    expect(cells[0].first).toBe(0);
    expect(cells.at(-1)!.last).toBe(639);
  });

  it("opens a lit section, and folds a long list of sources", async () => {
    const open = vi.fn();
    const rows = Array.from({ length: 9 }, (_, i) => ({ ...row(10, [2], [[2, `src${i}#2`]]), id: `s${i}`, title: `Source ${i}` }));
    render(<Strips rows={rows} label="Where the quotes come from" onOpen={open} labelOf={(r) => `Section ${r}`} />);
    const group = screen.getByRole("group", { name: "Where the quotes come from" });
    expect(within(group).getAllByText(/^Source \d$/)).toHaveLength(6);
    await userEvent.click(within(group).getByRole("button", { name: "Section src0#2: open the source" }));
    expect(open).toHaveBeenCalledWith("src0#2");
    await userEvent.click(within(group).getByRole("button", { name: "Show 3 more sources" }));
    expect(within(group).getAllByText(/^Source \d$/)).toHaveLength(9);
  });
});
