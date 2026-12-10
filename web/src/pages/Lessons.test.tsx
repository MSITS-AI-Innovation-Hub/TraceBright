import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { Transport } from "../api/client";
import type { LessonView } from "../api/types";
import { renderWith, sampleClient } from "../test/render";
import type { RunSummary } from "../api/types";
import { groupLessons, Lessons, namedDrafts } from "./Lessons";

// Made-up lessons in the shape GET /lessons answers, newest first.
const SAMPLING: LessonView = {
  lesson_id: "run-b-7.p2",
  procedure: "Routine case review of closed files",
  procedure_id: "case-review",
  procedure_name: "Routine case review",
  block_id: "7.p2",
  where: "Section 7, Sampling process",
  before: "The reviewer picks 10 percent of closed files.",
  after: "The reviewer picks 6 files per counselor each quarter.",
  staff_note: null,
  date: "2026-11-28",
  run_id: "run-b",
  cited: [],
  doubt: null,
  replaces: ["run-a-7.p2"],
  replaced_by: null,
  used_by: [{ run_id: "run-c", title: "Routine case review, December" }],
};
const DEADLINE: LessonView = {
  lesson_id: "run-b-7.4",
  procedure: "Routine case review of closed files",
  procedure_id: "case-review",
  procedure_name: "Routine case review",
  block_id: "7.4",
  where: "Step 7.4",
  before: "The reviewer sends the findings to the supervisor.",
  after: "The reviewer sends the findings to the supervisor within 60 days.",
  staff_note: "Office practice since 2025.",
  date: "2026-11-28",
  run_id: "run-b",
  cited: ["34 CFR 361.47 (Record of services)"],
  doubt: "The edited part cited 34 CFR 361.47, whose quoted words do not hold 60.",
  replaces: [],
  replaced_by: null,
  used_by: [],
};
const OLDER: LessonView = {
  ...SAMPLING,
  lesson_id: "run-a-7.p2",
  procedure: "Routine case review",
  before: "The reviewer picks a sample of closed files.",
  after: "The reviewer picks 10 percent of closed files.",
  date: "2026-11-20",
  run_id: "run-a",
  replaces: [],
  replaced_by: { lesson_id: "run-b-7.p2", date: "2026-11-28" },
  used_by: [],
};
const TYPED: LessonView = {
  lesson_id: "run-t-2.p1",
  procedure: "Review of travel claims",
  procedure_id: null,
  procedure_name: null,
  block_id: "2.p1",
  where: null,
  before: "This procedure covers travel claims.",
  after: "This procedure covers travel claims over 500 dollars only.",
  staff_note: null,
  date: "2026-11-25",
  run_id: "run-t",
  used_by: [],
};

/** A sample client whose GET /lessons answers these lessons, and whose DELETE takes one away. */
function withLessons(rows: LessonView[]) {
  let kept = [...rows];
  const removed: string[] = [];
  const client = sampleClient((inner): Transport => async (url, init) => {
    const path = new URL(url, "http://x").pathname;
    if (path.endsWith("/lessons") && (init.method ?? "GET") === "GET") return Response.json(kept);
    const match = path.match(/\/lessons\/([^/]+)$/);
    if (match && init.method === "DELETE") {
      const id = decodeURIComponent(match[1]);
      removed.push(id);
      kept = kept.filter((l) => l.lesson_id !== id);
      return new Response("", { status: 200 });
    }
    return inner(url, init);
  });
  return { client, removed };
}

const group = (name: string) => screen.getByRole("region", { name: new RegExp(`^${name}`) });

describe("lessons", () => {
  it("groups lessons under their procedure, with a count and who may use them", async () => {
    renderWith(<Lessons />, withLessons([SAMPLING, DEADLINE, TYPED, OLDER]).client);
    const board = await screen.findByRole("region", { name: /^Routine case review/ });
    expect(within(board).getByRole("heading", { level: 2 })).toHaveTextContent("Routine case review 3");
    expect(board).toHaveTextContent("Used only by later drafts of this procedure.");
    expect(within(board).getAllByRole("listitem")).toHaveLength(3);
    const typed = group("Review of travel claims");
    expect(typed).toHaveTextContent("Typed request. Offered only to typed requests");
    expect(within(typed).getAllByRole("listitem")).toHaveLength(1);
    expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual([
      "Routine case review 3",
      "Review of travel claims 1",
    ]);
  });

  it("names the part, marks it MDRS practice and says who decided and when", async () => {
    renderWith(<Lessons />, withLessons([SAMPLING]).client);
    const item = (await screen.findByRole("heading", { name: "Section 7, Sampling process", level: 3 })).closest("li")!;
    expect(within(item).getByText("MDRS practice")).toBeInTheDocument();
    expect(item).toHaveTextContent("Staff edit, Nov 28, 2026");
    expect(item.querySelector("del")).toHaveTextContent("10 percent of closed files");
    expect(item.querySelector("ins")).toHaveTextContent("6 files per counselor each quarter");
    expect(item).not.toHaveTextContent("7.p2");
    expect(within(item).queryByText("Needs review")).toBeNull();
  });

  it("shows a doubt as needs review, with its sentence and what the part cited", async () => {
    renderWith(<Lessons />, withLessons([DEADLINE]).client);
    const item = (await screen.findByRole("heading", { name: "Step 7.4" })).closest("li")!;
    expect(within(item).getByText("Needs review")).toBeInTheDocument();
    expect(item).toHaveTextContent("whose quoted words do not hold 60.");
    expect(item).toHaveTextContent("Cited34 CFR 361.47 (Record of services)");
    expect(item).toHaveTextContent("NoteOffice practice since 2025.");
  });

  it("shows a replaced lesson last, tagged with the later edit's date", async () => {
    renderWith(<Lessons />, withLessons([OLDER, SAMPLING]).client);
    const items = within(await screen.findByRole("region", { name: /^Routine case review/ })).getAllByRole("listitem");
    expect(items[0]).toHaveTextContent("Staff edit, Nov 28, 2026");
    expect(items[1]).toHaveClass("is-replaced");
    expect(within(items[1]).getByText("Replaced")).toBeInTheDocument();
    expect(items[1]).toHaveTextContent("Replaced byStaff edit, Nov 28, 2026");
    expect(within(items[0]).queryByText("Replaced")).toBeNull();
  });

  it("links the draft it came from and the drafts that used it since", async () => {
    renderWith(<Lessons />, withLessons([SAMPLING, DEADLINE]).client);
    const used = (await screen.findByRole("heading", { name: "Section 7, Sampling process" })).closest("li")!;
    expect(within(used).getByRole("link", { name: "Routine case review of closed files" })).toHaveAttribute("href", "#/runs/run-b");
    expect(within(used).getByRole("link", { name: "Routine case review, December" })).toHaveAttribute("href", "#/runs/run-c");
    const unused = screen.getByRole("heading", { name: "Step 7.4" }).closest("li")!;
    expect(unused).toHaveTextContent("Used inNot yet");
  });

  it("dates the drafts it came from and was used in when their titles are the same, and only then", async () => {
    const run = (run_id: string, state: RunSummary["state"], started: string, updated = started): RunSummary => ({ run_id, request: "", title: "Routine case review", state, open_flags: 0, model: null, started, updated });
    const same: LessonView = {
      ...SAMPLING,
      procedure: "Routine case review",
      used_by: [
        { run_id: "run-c", title: "Routine case review" },
        { run_id: "run-d", title: "Routine case review" },
        { run_id: "run-e", title: "Annual risk assessment" },
      ],
    };
    const runs = new Map([
      ["run-c", run("run-c", "ready", "2026-11-29T10:00:00")],
      ["run-d", run("run-d", "finalized", "2026-11-30T10:00:00", "2026-12-01T10:00:00")],
    ]);
    const named = namedDrafts(same, runs);
    expect(named.from.when).toBe("Finalized Nov 28, 2026");
    expect(named.used.map((u) => u.when)).toEqual(["Draft Nov 29, 2026", "Finalized Dec 1, 2026", null]);
    // Different titles need no dates.
    expect(namedDrafts(SAMPLING, runs)).toEqual({ from: expect.objectContaining({ when: null }), used: [expect.objectContaining({ when: null })] });
    // On the page, beside each link.
    const client = withLessons([same]).client;
    const dated = { ...client, listRuns: async () => [...runs.values()] };
    renderWith(<Lessons />, dated as typeof client);
    const item = (await screen.findByRole("heading", { name: "Section 7, Sampling process" })).closest("li")!;
    await vi.waitFor(() => expect(item).toHaveTextContent("FromRoutine case review · Finalized Nov 28, 2026"));
    expect(item).toHaveTextContent("Used inRoutine case review · Draft Nov 29, 2026, Routine case review · Finalized Dec 1, 2026, Annual risk assessment");
  });

  it("shows a typed request's lesson without a part when none was recorded", async () => {
    renderWith(<Lessons />, withLessons([TYPED]).client);
    const typed = await screen.findByRole("region", { name: /^Review of travel claims/ });
    expect(within(typed).queryByRole("heading", { level: 3 })).toBeNull();
    expect(within(typed).getByRole("button", { name: "Remove lesson" })).toBeInTheDocument();
    expect(typed).not.toHaveTextContent("2.p1");
  });

  it("asks once before removing a lesson, then removes only that one", async () => {
    const { client, removed } = withLessons([SAMPLING, DEADLINE]);
    const remove = vi.spyOn(client, "removeLesson");
    renderWith(<Lessons />, client);
    await userEvent.click(await screen.findByRole("button", { name: "Remove lesson on Step 7.4" }));
    expect(remove).not.toHaveBeenCalled();
    expect(screen.getByText("Stop using this lesson? Drafts that already used it keep their words.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Remove lesson" }));
    expect(remove).toHaveBeenCalledWith("run-b-7.4");
    expect(removed).toEqual(["run-b-7.4"]);
    await screen.findByRole("heading", { name: "Routine case review 1" });
    expect(screen.queryByRole("heading", { name: "Step 7.4" })).toBeNull();
    expect(screen.getByRole("heading", { name: "Section 7, Sampling process" })).toBeInTheDocument();
  });

  it("says the earlier edit will be followed again when removing the lesson that replaced it", async () => {
    renderWith(<Lessons />, withLessons([SAMPLING, DEADLINE, OLDER]).client);
    // the lesson in use comes first; the one it replaced, with the same part, last
    const [newer] = await screen.findAllByRole("button", { name: "Remove lesson on Section 7, Sampling process" });
    await userEvent.click(newer);
    const confirm = screen.getByRole("group", { name: "Confirm removal" });
    expect(confirm).toHaveTextContent("The earlier edit of Nov 20, 2026 will be followed again.");
    await userEvent.click(within(confirm).getByRole("button", { name: "Keep" }));
    await userEvent.click(screen.getByRole("button", { name: "Remove lesson on Step 7.4" }));
    expect(screen.getByRole("group", { name: "Confirm removal" })).not.toHaveTextContent("followed again");
  });

  it("shows the earlier edit in use again once the lesson that replaced it is removed", async () => {
    renderWith(<Lessons />, withLessons([SAMPLING, OLDER]).client);
    const [newer] = await screen.findAllByRole("button", { name: "Remove lesson on Section 7, Sampling process" });
    await userEvent.click(newer);
    await userEvent.click(screen.getByRole("button", { name: "Remove lesson" }));
    await screen.findByRole("heading", { name: "Routine case review 1" });
    expect(screen.queryByText("Replaced")).toBeNull();
    expect(screen.getByRole("listitem")).not.toHaveClass("is-replaced");
  });

  it("says nothing of an earlier edit that is no longer listed", async () => {
    renderWith(<Lessons />, withLessons([SAMPLING]).client);
    await userEvent.click(await screen.findByRole("button", { name: "Remove lesson on Section 7, Sampling process" }));
    expect(screen.getByRole("group", { name: "Confirm removal" })).not.toHaveTextContent("followed again");
  });

  it("can keep a lesson after all", async () => {
    renderWith(<Lessons />);
    await userEvent.click(await screen.findByRole("button", { name: "Remove lesson on Step 7.1" }));
    await userEvent.click(screen.getByRole("button", { name: "Keep" }));
    expect(screen.getByRole("button", { name: "Remove lesson on Step 7.1" })).toBeInTheDocument();
  });

  it("says when removing did not work, and keeps the lesson", async () => {
    const client = sampleClient((inner): Transport => async (url, init) =>
      init.method === "DELETE" ? Response.json({ message: "TraceBright could not reach the saved lessons just now." }, { status: 503 }) : inner(url, init),
    );
    renderWith(<Lessons />, client);
    await userEvent.click(await screen.findByRole("button", { name: "Remove lesson on Step 7.1" }));
    await userEvent.click(screen.getByRole("button", { name: "Remove lesson" }));
    expect(await screen.findByText(/could not reach the saved lessons/)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Step 7.1" })).toBeInTheDocument();
  });

  it("shows the sample lesson under its board procedure, and the empty page once it is removed", async () => {
    const client = sampleClient();
    const remove = vi.spyOn(client, "removeLesson");
    renderWith(<Lessons />, client);
    const board = await screen.findByRole("region", { name: /^Routine case review/ });
    expect(board).toHaveTextContent("Staff edit, Nov 24, 2026");
    expect(board.querySelector("ins")).toHaveTextContent("6 files per counselor per quarter;");
    await userEvent.click(screen.getByRole("button", { name: "Remove lesson on Step 7.1" }));
    await userEvent.click(screen.getByRole("button", { name: "Remove lesson" }));
    expect(remove).toHaveBeenCalledWith("lesson-sample-1");
    expect(await screen.findByText("Nothing learned yet.")).toBeInTheDocument();
    expect(screen.getByText("Lessons appear when staff edit a draft of a procedure on the board and finalize it.")).toBeInTheDocument();
  });
});

describe("grouping lessons", () => {
  it("keeps a typed request apart from a board procedure of the same title, and puts replaced lessons last", () => {
    const sameTitle = { ...TYPED, lesson_id: "t2", procedure: "Routine case review of closed files" };
    const groups = groupLessons([OLDER, SAMPLING, sameTitle]);
    expect(groups.map((g) => [g.name, g.typed, g.lessons.map((l) => l.lesson_id)])).toEqual([
      ["Routine case review", false, ["run-b-7.p2", "run-a-7.p2"]],
      ["Routine case review of closed files", true, ["t2"]],
    ]);
  });

  it("falls back to the draft's title when the board name is missing", () => {
    const [only] = groupLessons([{ ...SAMPLING, procedure_name: null }]);
    expect(only.name).toBe("Routine case review of closed files");
  });
});
