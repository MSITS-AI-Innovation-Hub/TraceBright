import { render } from "@testing-library/react";
import { useState, type ReactElement, type ReactNode } from "react";
import { vi } from "vitest";
import { createClient, type Client, type Transport } from "../api/client";
import { ClientContext } from "../api/context";
import { sampleFetch, sectionByRef } from "../api/samples";
import { simulate } from "../api/simulator";
import type { Draft, RunView } from "../api/types";
import { BarContext } from "../components/BarSlots";
import { CommandMenu } from "../components/CommandMenu";
import { Toast } from "../components/Toast";
import { RunDesk } from "../desk/RunDesk";
import draftFile from "../../../tests/fixtures/draft-new-procedure.json";
import readyFile from "../../../tests/fixtures/status-ready.json";

export const SAMPLE_RUN = "sample-new-procedure";

/** A client answered by the sample backend, optionally wrapped to fail or record. */
export function sampleClient(wrap?: (inner: Transport) => Transport): Client {
  return createClient(wrap ? wrap(sampleFetch) : sampleFetch);
}

/** The page's frame around a screen: the bar's slots, the command menu, the toasts. */
export function Shell({ children }: { children: ReactNode }) {
  const [mid, setMid] = useState<HTMLElement | null>(null);
  const [act, setAct] = useState<HTMLElement | null>(null);
  return (
    <BarContext.Provider value={{ mid, act }}>
      <header>
        <div data-testid="bar-mid" ref={setMid} />
        <div data-testid="bar-act" ref={setAct} />
      </header>
      {children}
      <CommandMenu />
      <Toast />
    </BarContext.Provider>
  );
}

export function renderWith(ui: ReactElement, client: Client = sampleClient()) {
  return { client, ...render(<ClientContext.Provider value={client}><Shell>{ui}</Shell></ClientContext.Provider>) };
}

export function sampleDraft(): Draft {
  return JSON.parse(JSON.stringify(draftFile)) as Draft;
}

/** A finished run saved before the live contract: no reading progress, no activity. */
export function readyView(draft: Draft = sampleDraft()): RunView {
  return { status: JSON.parse(JSON.stringify(readyFile)), draft };
}

/** A finished run with everything the live contract records. */
export function liveReadyView(draft: Draft = sampleDraft()): RunView {
  const started = Date.parse(readyFile.started);
  const sim = simulate({ runId: SAMPLE_RUN, request: readyFile.request, model: readyFile.model, started, speed: 1, now: started + 200_000, draft, sectionOf: sectionByRef });
  return { status: sim.status, draft };
}

/** The run screen showing a given view, as the server would answer it. */
export function renderRun(view: RunView = readyView(), client: Client = sampleClient()) {
  const getRun = vi.fn(async () => JSON.parse(JSON.stringify(view)) as RunView);
  const getRunStatus = vi.fn(async () => ({ status: JSON.parse(JSON.stringify(view.status)), draft: null }) as RunView);
  const wrapped = { ...client, getRun, getRunStatus } as Client;
  return { ...renderWith(<RunDesk runId={view.status.run_id} />, wrapped), getRun, getRunStatus };
}
