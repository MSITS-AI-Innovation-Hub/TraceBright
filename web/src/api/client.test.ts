import { describe, expect, it, vi } from "vitest";
import { createClient, getKey, KeyRejected, on, setKey, type Transport } from "./client";
import { sampleDraft } from "../test/render";

function recorder(status = 200, body: unknown = {}) {
  const calls: { url: string; init: RequestInit }[] = [];
  const transport: Transport = async (url, init) => {
    calls.push({ url, init });
    return new Response(JSON.stringify(body), { status });
  };
  return { calls, transport };
}

describe("client", () => {
  it("sends the access key with every call", async () => {
    setKey("team-key");
    const { calls, transport } = recorder();
    const client = createClient(transport, "https://api.example.test");
    await client.startRun({ request: "Draft a procedure" });
    await client.listRuns();
    await client.getRun("r1");
    await client.getRunStatus("r1");
    await client.saveDraft("r1", sampleDraft());
    await client.finalize("r1", sampleDraft());
    await client.wordLink("r1");
    await client.getSection("34-cfr-361#361.47");
    await client.getLibrary();
    await client.getLessons();
    await client.removeLesson("lesson-1");
    await client.getModels();
    expect(calls).toHaveLength(12);
    for (const call of calls) {
      expect((call.init.headers as Record<string, string>)["x-access-key"]).toBe("team-key");
    }
    expect(calls.map((c) => `${c.init.method} ${c.url.replace("https://api.example.test", "")}`)).toEqual([
      "POST /runs",
      "GET /runs",
      "GET /runs/r1",
      "GET /runs/r1?part=status",
      "PUT /runs/r1/draft",
      "POST /runs/r1/finalize",
      "GET /runs/r1/word",
      "GET /sections/34-cfr-361/361.47",
      "GET /library",
      "GET /lessons",
      "DELETE /lessons/lesson-1",
      "GET /models",
    ]);
  });

  it("clears the key and says so when the server answers 401", async () => {
    setKey("old-key");
    const rejected = vi.fn();
    const stop = on("keyRejected", rejected);
    const client = createClient(recorder(401, { message: "no" }).transport);
    await expect(client.listRuns()).rejects.toBeInstanceOf(KeyRejected);
    expect(getKey()).toBeNull();
    expect(rejected).toHaveBeenCalledOnce();
    stop();
  });

  it("sends the chosen model and an attachment with a new run", async () => {
    const { calls, transport } = recorder(200, { run_id: "r9" });
    const client = createClient(transport);
    const file = new File(["older draft text"], "older.txt", { type: "text/plain" });
    await client.startRun({ request: " Draft it ", model: "us.anthropic.claude-sonnet-4-6", attachment: file, notes: "n" });
    const body = JSON.parse(String(calls[0].init.body));
    expect(body.request).toBe("Draft it");
    expect(body.model).toBe("us.anthropic.claude-sonnet-4-6");
    expect(body.notes).toBe("n");
    expect(body.attachment_name).toBe("older.txt");
    expect(atob(body.attachment_base64)).toBe("older draft text");
  });

  it("shows the server's plain message, never a code", async () => {
    const client = createClient(recorder(400, { message: "Pick another model." }).transport);
    await expect(client.startRun({ request: "x" })).rejects.toThrow("Pick another model.");
    const silent = createClient(recorder(500, {}).transport);
    await expect(silent.listRuns()).rejects.toThrow(/did not expect/);
  });

  it("reports when the server cannot be reached", async () => {
    const seen: boolean[] = [];
    const stop = on("connection", (ok) => seen.push(ok));
    const client = createClient(async () => {
      throw new TypeError("Failed to fetch");
    });
    await expect(client.listRuns()).rejects.toThrow("Cannot reach TraceBright.");
    expect(seen).toEqual([false]);
    stop();
  });
});
