// Documents staff add, in sample mode: the server's routes (POST /library, DELETE /library/{id}, and the added rows,
// sections and words in GET /library, /library/{id} and /sections) for this tab only. Sample mode reads .txt files and
// cuts them at blank lines into parts of about 1,500 characters; it does not read Word files (the server does).
import type { Library, LibrarySource, LibrarySourceSections, Section } from "./types";

interface SampleDocument {
  row: LibrarySource;
  sections: Section[];
}

const MOST = 50;
const MAX_BYTES = 5 * 1024 * 1024;
const GROUP = 1500;
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

let held: SampleDocument[] = [];

/** Forget every document added in sample mode (tests). */
export function forgetSampleAdded(): void {
  held = [];
}

const reply = (status: number, body: unknown) =>
  new Response(body === undefined ? "" : JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

const slug = (text: string) => text.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 40).replace(/-+$/, "") || "part";
const same = (a: string, b: string) => a.replace(/\s+/g, " ").trim().toLowerCase() === b.replace(/\s+/g, " ").trim().toLowerCase();

function parts(text: string): string[] {
  const paragraphs = text.replace(/\r\n?/g, "\n").split(/\n\s*\n/).map((p) => p.trim()).filter(Boolean);
  const out: string[] = [];
  for (const p of paragraphs) {
    if (out.length && out[out.length - 1].length + p.length <= GROUP) out[out.length - 1] += `\n${p}`;
    else out.push(p);
  }
  return out;
}

function add(body: { title?: unknown; file_name?: unknown; content_base64?: unknown } | null, built: LibrarySource[]): Response {
  const title = String(body?.title ?? "").replace(/\s+/g, " ").trim();
  const name = String(body?.file_name ?? "").trim();
  if (!title) return reply(400, { message: "Give the document a title." });
  if (!/\.(docx|txt)$/i.test(name)) return reply(400, { message: "TraceBright can add .docx and .txt files only." });
  if (/\.docx$/i.test(name)) return reply(400, { message: "Sample mode reads .txt files only. Save it as .txt to try it here." });
  let bytes: Uint8Array;
  try {
    bytes = Uint8Array.from(atob(String(body?.content_base64 ?? "")), (c) => c.charCodeAt(0));
  } catch {
    return reply(400, { message: "That file could not be read. Try adding it again." });
  }
  if (bytes.length > MAX_BYTES) return reply(413, { message: "That file is larger than 5 MB." });
  const text = new TextDecoder().decode(bytes);
  const found = parts(text);
  if (!found.length) return reply(400, { message: "That file has no text in it." });
  if (held.length >= MOST) return reply(409, { message: `The library already holds ${MOST} documents added by staff, the most it can. Remove one first.` });
  if ([...built, ...held.map((d) => d.row)].some((s) => same(s.title, title)))
    return reply(409, { message: "A source with that title is already in the library. Choose another title." });
  const now = new Date();
  const day = `${MONTHS[now.getMonth()]} ${now.getDate()}, ${now.getFullYear()}`;
  const source_id = `added-${slug(title)}-${Math.random().toString(16).slice(2, 8).padEnd(6, "0")}`;
  const record = {
    source_id,
    title,
    url: `added:${name}`,
    retrieved: `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`,
    status: "in_force" as const,
    status_note: `Added by staff on ${day} from ${name}`,
    kind: "manual" as const,
    jurisdiction: "mdrs" as const,
    official: true,
  };
  const sections: Section[] = found.map((text, i) => ({
    ...record,
    section_id: String(i + 1).padStart(3, "0"),
    citation: `${title}, part ${i + 1}`,
    heading: text.split("\n")[0].slice(0, 80),
    text,
  })) as unknown as Section[];
  const covers = sections.slice(0, 3).map((s) => s.heading);
  const row: LibrarySource = {
    ...record,
    covers: sections.length > 3 ? `${covers.join("; ")}; and ${sections.length - 3} more` : covers.join("; "),
    section_count: sections.length,
    added: { on: now.toISOString(), file_name: name },
  };
  held.push({ row, sections });
  return reply(201, row);
}

/** The library with the documents added in this tab after the built sources, and adding offered. */
export function withSampleAdded(library: Library): Library {
  return { ...library, sources: [...library.sources, ...held.map((d) => d.row)], can_add: true };
}

/** An answer for an added document's route, or null when the route is another's. */
export function sampleAdded(method: string, parts_: string[], body: unknown, built: () => Promise<LibrarySource[]>): Promise<Response> | Response | null {
  if (method === "POST" && parts_.length === 1 && parts_[0] === "library") return built().then((list) => add(body as never, list));
  const id = parts_[1] ?? "";
  if (!id.startsWith("added-")) return null;
  const doc = held.find((d) => d.row.source_id === id);
  if (parts_[0] === "library" && parts_.length === 2 && method === "DELETE") {
    if (!doc) return reply(404, { message: "This source is not in the TraceBright library." });
    held = held.filter((d) => d !== doc);
    return reply(200, { source_id: id, removed: true });
  }
  if (parts_[0] === "library" && parts_.length === 2 && method === "GET") {
    if (!doc) return reply(404, { message: "This source is not in the TraceBright library." });
    const answer: LibrarySourceSections = { source_id: id, sections: doc.sections.map((s, i) => ({ section_id: s.section_id, label: `part ${i + 1}`, heading: s.heading })) };
    return reply(200, answer);
  }
  if (parts_[0] === "sections" && parts_.length === 3 && method === "GET") {
    const section = doc?.sections.find((s) => s.section_id === parts_[2]);
    return section ? reply(200, section) : reply(404, { message: "This section is not in the TraceBright library." });
  }
  return null;
}
