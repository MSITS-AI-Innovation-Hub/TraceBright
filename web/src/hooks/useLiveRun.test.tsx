import { act, render } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Client } from "../api/client";
import { ApiError } from "../api/client";
import { ClientContext } from "../api/context";
import type { RunStatus, RunView } from "../api/types";
import { sampleClient } from "../test/render";
import { useStore } from "../lib/store";
import { useLiveRun, type LiveRun } from "./useLiveRun";
import writing from "../../../tests/fixtures/status-writing.json";

const status = (extra: Partial<RunStatus>): RunStatus => ({ ...(writing as RunStatus), ...extra });

function Probe({ runId, seen }: { runId: string; seen: (s: LiveRun) => void }) {
  const { store } = useLiveRun(runId);
  const value = useStore(store, (s) => s);
  seen(value);
  return null;
}

function mount(client: Client) {
  const seen: LiveRun[] = [];
  render(
    <ClientContext.Provider value={client}>
      <Probe runId="r1" seen={(s) => seen.push(s)} />
    </ClientContext.Provider>,
  );
  return seen;
}

describe("following a live run", () => {
  afterEach(() => vi.useRealTimers());

  it("asks for the cheap status every second and the full view only when a section is ready", async () => {
    vi.useFakeTimers();
    const statuses = [
      status({ sections_ready: [] }),
      status({ sections_ready: [], citations_checked: 3 }),
      status({ sections_ready: [1] }),
      status({ sections_ready: [1] }),
      status({ state: "ready", sections_ready: [1, 2] }),
    ];
    let s = 0;
    const getRunStatus = vi.fn(async (): Promise<RunView> => ({ status: statuses[Math.min(++s, statuses.length - 1)], draft: null }));
    const getRun = vi.fn(async (): Promise<RunView> => ({ status: statuses[s], draft: s >= 2 ? ({ sections: [] } as never) : null }));
    const seen = mount({ ...sampleClient(), getRun, getRunStatus } as Client);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(getRun).toHaveBeenCalledTimes(1);
    for (let i = 0; i < 4; i++) {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(1000);
      });
    }
    expect(getRunStatus).toHaveBeenCalledTimes(4);
    // The first view, then once when section 1 was ready, then once when the run was ready.
    expect(getRun).toHaveBeenCalledTimes(3);
    expect(seen.at(-1)!.view!.status.state).toBe("ready");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10_000);
    });
    expect(getRunStatus).toHaveBeenCalledTimes(4);
  });

  it("notes when the status last changed, and not when it stays the same", async () => {
    vi.useFakeTimers();
    const same = status({ sections_ready: [] });
    const getRunStatus = vi.fn(async (): Promise<RunView> => ({ status: same, draft: null }));
    const getRun = vi.fn(async (): Promise<RunView> => ({ status: same, draft: null }));
    const seen = mount({ ...sampleClient(), getRun, getRunStatus } as Client);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    const changed = seen.at(-1)!.changedAt;
    const renders = seen.length;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000);
    });
    expect(getRunStatus).toHaveBeenCalledTimes(5);
    expect(seen.at(-1)!.changedAt).toBe(changed);
    expect(seen.length).toBe(renders);
  });

  it("says plainly when the run does not exist", async () => {
    const getRun = vi.fn(async () => {
      throw new ApiError(404, "This draft was not found. It may have been removed.");
    });
    const seen = mount({ ...sampleClient(), getRun } as unknown as Client);
    await act(async () => {
      await new Promise((r) => setTimeout(r, 0));
    });
    expect(seen.at(-1)!.error).toBe("This draft was not found. It may have been removed.");
  });
});
