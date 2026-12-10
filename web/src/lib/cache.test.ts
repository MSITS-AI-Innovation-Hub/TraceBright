import { act, renderHook, waitFor } from "@testing-library/react";
import { createElement, type ReactNode } from "react";
import { describe, expect, it } from "vitest";
import { clearKey, createClient, setKey, type Client, type Transport } from "../api/client";
import { ClientContext } from "../api/context";
import { sampleFetch } from "../api/samples";
import type { RunSummary, RunView } from "../api/types";
import { useLiveRun } from "../hooks/useLiveRun";
import { readyView } from "../test/render";
import { Cache, cacheOf, forgetCache, KEEP_MS, PREFIX, useCached } from "./cache";
import { afterArchive, afterSave, afterStart, keepRun, keptRun, keys, startSession, startedRow } from "./reads";

/** A client answered by the sample backend, noting every address it asks. */
function counting(answer?: (url: string) => Response | null): { client: Client; asked: string[] } {
  const asked: string[] = [];
  const transport: Transport = async (url, init) => {
    asked.push(url);
    return answer?.(url) ?? sampleFetch(url, init);
  };
  return { client: createClient(transport), asked };
}

const row = (run_id: string, state: RunSummary["state"] = "ready", extra: Partial<RunSummary> = {}): RunSummary => ({
  run_id,
  request: "Draft a review procedure",
  title: "Routine review",
  state,
  open_flags: 2,
  model: null,
  started: "2026-11-27T10:00:00+00:00",
  updated: "2026-11-27T10:05:00+00:00",
  ...extra,
});

const storedKeys = (storage: Storage) => Array.from({ length: storage.length }, (_, i) => storage.key(i)!).filter((k) => k.startsWith(PREFIX));
/** A stored copy's own key, without the prefix and the access key's name. */
const own = (k: string) => k.slice(k.indexOf(".", PREFIX.length) + 1);

describe("the page's cache", () => {
  it("shows what it has at once, asks again quietly, and changes the screen only when the answer did", async () => {
    const client = createClient(sampleFetch);
    const cache = cacheOf(client);
    cache.put(keys.runs(), [row("a")], Date.now() - 60_000);
    let answer: RunSummary[] = [row("a")];
    let asks = 0;
    const ask = async () => {
      asks += 1;
      return answer;
    };
    const { result, rerender } = renderHook(() => useCached(client, keys.runs(), ask));
    expect(result.current.data?.map((r) => r.run_id)).toEqual(["a"]); // at once, with no wait
    expect(result.current.loading).toBe(false);
    const first = result.current.data;
    await waitFor(() => expect(asks).toBe(1));
    rerender();
    expect(result.current.data).toBe(first); // the same answer: nothing changed on screen
    answer = [row("b"), row("a")];
    act(() => result.current.reload());
    await waitFor(() => expect(result.current.data?.map((r) => r.run_id)).toEqual(["b", "a"]));
  });

  it("does not ask again within an answer's fresh time, and asks once for many screens at the same moment", async () => {
    const { client, asked } = counting();
    const cache = cacheOf(client);
    await Promise.all([cache.load(keys.library, () => client.getLibrary()), cache.load(keys.library, () => client.getLibrary())]);
    await cache.load(keys.library, () => client.getLibrary(), { whenStale: true });
    expect(asked.filter((a) => a === "/library")).toHaveLength(1);
  });

  it("keeps lists on this computer under the access key, and drafts and a section's words in this tab only", () => {
    const cache = cacheOf(createClient(sampleFetch));
    cache.put(keys.procedures, { divisions: [] });
    cache.put(keys.run("r1"), readyView());
    cache.put(keys.section("34-cfr-361#361.47"), { text: "words" });
    expect(storedKeys(localStorage).map(own)).toEqual(["procedures"]);
    expect(storedKeys(sessionStorage).map(own).sort()).toEqual(["run:r1", "section:34-cfr-361#361.47"]);
    // A new page on this computer, with the same key, finds them.
    const again = new Cache();
    expect(again.value(keys.procedures)).toEqual({ divisions: [] });
  });

  it("keeps nothing beyond memory when there is no access key, and nothing in storage for memory-only kinds", () => {
    const cache = cacheOf(createClient(sampleFetch));
    cache.put(keys.timeline("r1"), { run_id: "r1" });
    localStorage.removeItem("tracebright.key");
    cache.put(keys.modes, { modes: [] });
    expect(storedKeys(localStorage)).toEqual([]);
    expect(storedKeys(sessionStorage)).toEqual([]);
  });

  it("forgets everything when the key is cleared, and what was kept under another key when a new one is entered", () => {
    const client = createClient(sampleFetch);
    const cache = cacheOf(client);
    cache.put(keys.procedures, { divisions: [] });
    cache.put(keys.run("r1"), readyView());
    setKey("sample"); // the same key: kept
    expect(cache.value(keys.procedures)).toEqual({ divisions: [] });
    setKey("another key");
    expect(cache.value(keys.procedures)).toBeUndefined();
    expect(storedKeys(localStorage)).toEqual([]);
    setKey("sample");
    cache.put(keys.procedures, { divisions: [] });
    cache.put(keys.run("r1"), readyView());
    clearKey();
    expect(cache.value(keys.procedures)).toBeUndefined();
    expect(cache.value(keys.run("r1"))).toBeUndefined();
    expect(storedKeys(localStorage)).toEqual([]);
    expect(storedKeys(sessionStorage)).toEqual([]);
  });

  it("drops a stored answer older than seven days, and keeps only the newest few drafts in the tab", () => {
    const cache = cacheOf(createClient(sampleFetch));
    cache.put(keys.procedures, { divisions: [] }, Date.now() - KEEP_MS - 1000);
    expect(new Cache().value(keys.procedures)).toBeUndefined();
    for (let i = 0; i < 6; i++) cache.put(keys.run(`r${i}`), readyView(), Date.now() - (6 - i) * 1000);
    expect(storedKeys(sessionStorage).map(own).filter((k) => k.startsWith("run:")).sort()).toEqual(["run:r2", "run:r3", "run:r4", "run:r5"]);
  });

  it("after the page's own write, shows the change at once and asks the server again", async () => {
    const client = createClient(sampleFetch);
    const cache = cacheOf(client);
    cache.put(keys.runs(), [row("a"), row("b")]);
    cache.put(keys.runs(true), [row("a"), row("b")]);
    let asks = 0;
    const { result } = renderHook(() =>
      useCached(client, keys.runs(), async () => {
        asks += 1;
        return [row("b")];
      }),
    );
    await waitFor(() => expect(asks).toBe(0)); // fresh: not asked
    act(() => afterArchive(client, "a", true));
    expect(result.current.data?.map((r) => r.run_id)).toEqual(["b"]); // at once
    expect(cache.value<RunSummary[]>(keys.runs(true))?.find((r) => r.run_id === "a")?.archived).toBe(true);
    await waitFor(() => expect(asks).toBe(1)); // and asked again
    // Brought back: in the list again, in its place.
    act(() => afterArchive(client, "a", false));
    expect(cache.value<RunSummary[]>(keys.runs())?.map((r) => r.run_id).sort()).toEqual(["a", "b"]);
  });

  it("puts a draft just started in the lists and on its procedure at once, drafting", () => {
    const client = createClient(sampleFetch);
    const cache = cacheOf(client);
    cache.put(keys.runs(), [row("a")]);
    cache.put(keys.procedures, {
      divisions: [{ name: "D", procedures: [{ procedure_id: "p", name: "P", request: "x", described_in: "division draft", run: null, current: null, draft: null }] }],
    });
    afterStart(client, startedRow("new", { request: " Draft it ", procedure_id: "p", mode: "expert" }));
    const listed = cache.value<RunSummary[]>(keys.runs())!;
    expect(listed[0]).toMatchObject({ run_id: "new", state: "queued", request: "Draft it", mode: "expert", procedure_id: "p" });
    expect(cache.value<{ divisions: { procedures: { run: { run_id: string } }[] }[] }>(keys.procedures)!.divisions[0].procedures[0].run.run_id).toBe("new");
  });

  it("keeps a saved draft as the server checked it, with its open items counted in the lists", () => {
    const client = createClient(sampleFetch);
    const cache = cacheOf(client);
    const view = readyView();
    keepRun(client, view);
    cache.put(keys.runs(), [row(view.status.run_id, "ready", { open_flags: 99 })]);
    const checked = { ...view.draft!, title: "Checked again" };
    afterSave(client, view.status.run_id, checked);
    expect(keptRun(client, view.status.run_id)?.draft?.title).toBe("Checked again");
    expect(cache.value<RunSummary[]>(keys.runs())![0].open_flags).toBe(checked.flags.filter((f) => !f.resolved).length);
  });

  it("never keeps a draft still being written", () => {
    const client = createClient(sampleFetch);
    const view = readyView();
    const writing: RunView = { status: { ...view.status, state: "writing" }, draft: view.draft };
    keepRun(client, writing);
    expect(keptRun(client, view.status.run_id)).toBeNull();
    cacheOf(client).put(keys.run(view.status.run_id), writing); // even if one were put there by mistake
    expect(keptRun(client, view.status.run_id)).toBeNull();
    keepRun(client, view);
    expect(keptRun(client, view.status.run_id)?.status.state).toBe("ready");
  });

  it("starts a session with one request, which the screens asking meanwhile wait for", async () => {
    const { client, asked } = counting();
    const cache = cacheOf(client);
    void startSession(client);
    const [modes, runs] = await Promise.all([
      cache.load(keys.modes, () => client.getModes()),
      cache.load(keys.runs(), () => client.listRuns()),
      cache.load(keys.procedures, () => client.getProcedures()),
    ]);
    expect(asked).toEqual(["/start"]);
    expect(modes.modes.length).toBeGreaterThan(0);
    expect(runs.length).toBeGreaterThan(0);
    expect(cache.value(keys.settings)).toBeTruthy();
    expect(cache.value(keys.models)).toBeTruthy();
  });

  it("asks for a part on its own when the server could not make it, or has no /start", async () => {
    const partial = counting((url) => (url === "/start" ? new Response(JSON.stringify({ modes: null, settings: null, models: null, procedures: null, runs: [] })) : null));
    await startSession(partial.client);
    await cacheOf(partial.client).load(keys.modes, () => partial.client.getModes());
    expect(partial.asked).toContain("/modes");
    expect(partial.asked).not.toContain("/runs");
    forgetCache(); // another computer: nothing kept from the first
    const older = counting((url) => (url === "/start" ? new Response(JSON.stringify({ message: "TraceBright does not know that address." }), { status: 404 }) : null));
    await startSession(older.client);
    await cacheOf(older.client).load(keys.runs(), () => older.client.listRuns());
    expect(older.asked).toEqual(expect.arrayContaining(["/start", "/runs", "/procedures", "/modes"]));
  });
});

describe("a finished draft kept by the page", () => {
  const wrapper =
    (client: Client) =>
    ({ children }: { children: ReactNode }) =>
      createElement(ClientContext.Provider, { value: client }, children);

  it("opens at once from what was kept, and nothing changes when the server says the same", async () => {
    const view = readyView();
    let asked = 0;
    const client = createClient(async (url) => {
      asked += 1;
      return new Response(JSON.stringify(url.includes("part=status") ? { status: view.status, draft: null } : view));
    });
    keepRun(client, JSON.parse(JSON.stringify(view)));
    const { result } = renderHook(() => useLiveRun(view.status.run_id), { wrapper: wrapper(client) });
    const shown = result.current.store.get().view;
    expect(shown?.draft?.title).toBe(view.draft!.title); // before any answer
    await waitFor(() => expect(asked).toBe(1));
    await new Promise((r) => setTimeout(r, 20));
    expect(result.current.store.get().view).toBe(shown);
    expect(result.current.store.get().revision).toBe(0);
  });

  it("starts the report again when the server's answer differs from what was kept", async () => {
    const view = readyView();
    const finalized: RunView = { status: { ...view.status, state: "finalized" }, draft: { ...view.draft!, state: "finalized" } };
    const client = createClient(async () => new Response(JSON.stringify(finalized)));
    keepRun(client, view);
    const { result } = renderHook(() => useLiveRun(view.status.run_id), { wrapper: wrapper(client) });
    expect(result.current.store.get().view?.status.state).toBe("ready");
    await waitFor(() => expect(result.current.store.get().view?.status.state).toBe("finalized"));
    expect(result.current.store.get().revision).toBe(1);
    expect(keptRun(client, view.status.run_id)?.status.state).toBe("finalized");
  });

  it("is never shown for a draft being written, which is followed live from the start", async () => {
    const view = readyView();
    const writing = { status: { ...view.status, state: "writing" as const, sections_ready: [] }, draft: null };
    const client = createClient(async () => new Response(JSON.stringify(writing)));
    cacheOf(client).put(keys.run(view.status.run_id), view); // an old copy from before it was redrafted
    cacheOf(client).put(keys.run(view.status.run_id), { ...view, status: { ...view.status, state: "writing" } });
    const { result } = renderHook(() => useLiveRun(view.status.run_id, 50), { wrapper: wrapper(client) });
    expect(result.current.store.get().view).toBeNull();
    await waitFor(() => expect(result.current.store.get().view?.status.state).toBe("writing"));
  });
});
