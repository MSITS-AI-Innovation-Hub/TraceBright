// The one place the page talks to the backend. Every call carries the access key.
// With VITE_USE_SAMPLES=1 the answers come from the Part 0 sample files instead of the server.
import { forgetCache } from "../lib/cache";
import { forgetAllDrafts } from "../lib/storage";
import type {
  AssistAnswer,
  Draft,
  FinalizeResult,
  LessonView,
  Library,
  LibrarySource,
  LibrarySourceSections,
  ModelChoice,
  Modes,
  Preflight,
  ProcedureHistory,
  Procedures,
  RunSummary,
  RunView,
  Settings,
  Section,
  StartAnswer,
  StartRunInput,
  Timeline,
} from "./types";

export type Transport = (url: string, init: RequestInit) => Promise<Response>;

const KEY_NAME = "tracebright.key";

export function getKey(): string | null {
  return localStorage.getItem(KEY_NAME);
}

export function setKey(key: string): void {
  // What was kept under another key is not this key's to see.
  if (getKey() !== key) forgetCache();
  localStorage.setItem(KEY_NAME, key);
}

/** Signs this browser out: the key goes, and so does every copy of a draft and every answer kept here. */
export function clearKey(): void {
  localStorage.removeItem(KEY_NAME);
  forgetAllDrafts();
  forgetCache();
}

/** The server refused the access key. The key has been cleared. */
export class KeyRejected extends Error {
  constructor() {
    super("That key was not accepted.");
  }
}

/** The server could not be reached at all. */
export class Unreachable extends Error {
  constructor() {
    super("Cannot reach TraceBright.");
  }
}

/** The server answered with a plain message for staff. */
export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

type Events = { keyRejected: () => void; connection: (ok: boolean) => void };
const listeners: { [K in keyof Events]: Set<Events[K]> } = { keyRejected: new Set(), connection: new Set() };

export function on<K extends keyof Events>(event: K, fn: Events[K]): () => void {
  listeners[event].add(fn);
  return () => listeners[event].delete(fn);
}

function emit<K extends keyof Events>(event: K, ...args: Parameters<Events[K]>): void {
  for (const fn of listeners[event]) (fn as (...a: Parameters<Events[K]>) => void)(...args);
}

async function fileToBase64(file: File): Promise<string> {
  const bytes = new Uint8Array(await file.arrayBuffer());
  let binary = "";
  for (let i = 0; i < bytes.length; i += 0x8000) {
    binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  }
  return btoa(binary);
}

export function createClient(transport: Transport, base = "") {
  async function call<T>(method: string, path: string, body?: unknown, more: RequestInit = {}): Promise<T> {
    const headers: Record<string, string> = { "x-access-key": getKey() ?? "" };
    if (body !== undefined) headers["content-type"] = "application/json";
    let response: Response;
    try {
      response = await transport(base + path, {
        ...more,
        method,
        headers,
        body: body === undefined ? undefined : JSON.stringify(body),
      });
    } catch {
      emit("connection", false);
      throw new Unreachable();
    }
    emit("connection", true);
    if (response.status === 401) {
      clearKey();
      emit("keyRejected");
      throw new KeyRejected();
    }
    const text = await response.text();
    const data = text ? JSON.parse(text) : null;
    if (!response.ok) {
      const message =
        data && typeof data.message === "string"
          ? data.message
          : "Something went wrong that TraceBright did not expect. What was done so far is saved.";
      throw new ApiError(response.status, message);
    }
    return data as T;
  }

  const encode = (value: string) => encodeURIComponent(value);

  return {
    async startRun(input: StartRunInput): Promise<{ run_id: string }> {
      const body: Record<string, unknown> = { request: input.request.trim(), model: input.model ?? null };
      if (input.mode) body.mode = input.mode;
      if (input.procedure_id) body.procedure_id = input.procedure_id;
      if (input.notes?.trim()) body.notes = input.notes.trim();
      if (input.attachment) {
        body.attachment_name = input.attachment.name;
        body.attachment_base64 = await fileToBase64(input.attachment);
      }
      return call("POST", "/runs", body);
    },
    /** The newest drafts, without the archived ones unless asked for. */
    listRuns: (options: { archived?: boolean } = {}) => call<RunSummary[]>("GET", options.archived ? "/runs?archived=1" : "/runs"),
    /** Archive a draft, or bring it back. Nothing is deleted; a refusal comes back in plain words. */
    archiveRun: (runId: string, archived: boolean) =>
      call<{ run_id: string; archived: boolean }>("PUT", `/runs/${encode(runId)}/archive`, { archived }),
    /** Take a finalized current version off the board, said plainly: the version finalized before it, if any, is current
     * again. Nothing is deleted. */
    withdrawRun: (runId: string) =>
      call<{ run_id: string; archived: boolean }>("PUT", `/runs/${encode(runId)}/archive`, { archived: true, withdraw_current: true }),
    getRun: (runId: string) => call<RunView>("GET", `/runs/${encode(runId)}`),
    /** The status alone, cheap enough to ask every second while a run works. */
    getRunStatus: (runId: string) => call<RunView>("GET", `/runs/${encode(runId)}?part=status`),
    /** The server checks every citation again on save and may answer with the draft as checked. */
    saveDraft: (runId: string, draft: Draft) =>
      call<{ saved?: string; draft?: Draft } | null>("PUT", `/runs/${encode(runId)}/draft`, draft),
    finalize: (runId: string, draft: Draft) =>
      call<FinalizeResult>("POST", `/runs/${encode(runId)}/finalize`, draft),
    wordLink: (runId: string) => call<{ url: string }>("GET", `/runs/${encode(runId)}/word`),
    /** With a run id, sections that run saved from the web are found too. */
    getSection: (sectionRef: string, runId?: string) => {
      const [sourceId, sectionId] = sectionRef.split("#");
      const run = runId ? `?run=${encode(runId)}` : "";
      return call<Section>("GET", `/sections/${encode(sourceId)}/${encode(sectionId)}${run}`);
    },
    /** Always checked with the server (an unchanged list costs no body): staff may have added or removed a document. */
    getLibrary: () => call<Library>("GET", "/library", undefined, { cache: "no-cache" }),
    /** Add a document staff chose (.docx or .txt): answers its row in the list. A refusal comes back in plain words. */
    addLibraryDocument: async (title: string, file: File) =>
      call<LibrarySource>("POST", "/library", { title, file_name: file.name, content_base64: await fileToBase64(file) }),
    removeLibraryDocument: (sourceId: string) => call<{ source_id: string; removed: boolean }>("DELETE", `/library/${encode(sourceId)}`),
    /** One source's sections in order: number and heading, no text. */
    getLibrarySource: (sourceId: string) => call<LibrarySourceSections>("GET", `/library/${encode(sourceId)}`),
    getLessons: () => call<LessonView[]>("GET", "/lessons"),
    removeLesson: (lessonId: string) => call<void>("DELETE", `/lessons/${encode(lessonId)}`),
    getModels: () => call<ModelChoice[]>("GET", "/models"),
    /** The modes in force now, and whether there is a choice of models and which is in use. */
    getModes: () => call<Modes>("GET", "/modes"),
    getSettings: () => call<Settings>("GET", "/settings"),
    /** True for the newer models, false for the agency's AWS models. A refusal comes back as a plain-word
     * message, to show as it is. */
    setOutsideModels: (on: boolean) => call<Settings>("PUT", "/settings", { outside_models: on }),
    getProcedures: () => call<Procedures>("GET", "/procedures"),
    /** Every draft made for one procedure, newest first. */
    getHistory: (procedureId: string) => call<ProcedureHistory>("GET", `/procedures/${encode(procedureId)}/history`),
    /** The last check when it is recent, with its time; `fresh` runs every check now. */
    getPreflight: ({ fresh = false }: { fresh?: boolean } = {}) => call<Preflight>("GET", fresh ? "/preflight?fresh=1" : "/preflight"),
    /** What the first screen and the side menu need, in one answer; a part the server could not make is null. */
    getStart: () => call<StartAnswer>("GET", "/start"),
    getTimeline: (runId: string) => call<Timeline>("GET", `/runs/${encode(runId)}/timeline`),
    /** Look for stored sources that could support a part. Takes 10 to 20 seconds. */
    findSource: (runId: string, blockId: string) =>
      call<AssistAnswer>("POST", `/runs/${encode(runId)}/assist`, { block_id: blockId, kind: "find_source" }),
  };
}

export type Client = ReturnType<typeof createClient>;

export const USE_SAMPLES = import.meta.env.VITE_USE_SAMPLES === "1";

const sampleTransport: Transport = async (url, init) => {
  const { sampleFetch } = await import("./samples");
  return sampleFetch(url, init);
};

export const client: Client = createClient(
  USE_SAMPLES ? sampleTransport : (url, init) => fetch(url, init),
  USE_SAMPLES ? "" : (import.meta.env.VITE_API_URL ?? "").replace(/\/$/, ""),
);
