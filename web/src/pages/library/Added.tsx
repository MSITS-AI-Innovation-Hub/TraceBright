// Documents staff add to the Source library (POST /library): the "Add document" button at the top right and its small
// dialog (a .docx or .txt file of 5 MB at most, a title from its name, Add or Cancel), the "Added by staff" tag, and
// Remove with one confirmation (DELETE /library/{id}). The server reads the file, cuts it into sections and keeps it;
// the next draft searches and quotes it like any source. The page keeps its list of sources up to date itself.
import { useEffect, useId, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { useClient } from "../../api/context";
import type { Library, LibrarySource } from "../../api/types";
import { Icon } from "../../components/Icon";
import { cacheOf, PREFIX } from "../../lib/cache";
import { keys } from "../../lib/reads";

export const MAX_BYTES = 5 * 1024 * 1024;
export const TITLE_MOST = 200;
/** What staff are told in the dialog: true wherever a document can be added. */
export const USED = "The AI models can search and quote its text in new drafts.";

/** "48 KB", "1.2 MB". */
export function fileSize(bytes: number): string {
  return bytes >= 1_000_000 ? `${(bytes / 1_000_000).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1000))} KB`;
}

/** Why a file cannot be added, before it is sent, or null. The server checks again. */
export function fileProblem(file: { name: string; size: number }): string | null {
  if (!/\.(docx|txt)$/i.test(file.name)) return "TraceBright can add .docx and .txt files only.";
  if (file.size > MAX_BYTES) return "That file is larger than 5 MB.";
  if (file.size === 0) return "That file is empty.";
  return null;
}

/** A title from a file's name: "case_review_checklist.docx" and "case-review-checklist.txt" give "Case review
 * checklist"; a name with spaces keeps its hyphens ("Self-assessment guide.docx"). */
export function titleFrom(fileName: string): string {
  let words = fileName.replace(/\.(docx|txt)$/i, "").replace(/_+/g, " ");
  if (!/\s/.test(words)) words = words.replace(/-+/g, " ");
  words = words.replace(/\s+/g, " ").trim().slice(0, TITLE_MOST);
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/** The page once kept documents as a preview in the browser; those copies are no use now. */
export function forgetPreviews(): void {
  try {
    for (let i = localStorage.length - 1; i >= 0; i--) {
      const key = localStorage.key(i);
      if (key?.startsWith(PREFIX) && key.endsWith(".previews")) localStorage.removeItem(key);
    }
  } catch {
    // Storage that cannot be read holds nothing to clear.
  }
}

/** A document staff added: a filled tag, its shape and its words. */
export function AddedTag() {
  return (
    <span className="tag lb-added">
      <Icon name="pencil" />
      Added by staff
    </span>
  );
}

const FOCUSABLE = 'button:not([disabled]), input:not([type="file"]):not([disabled]), [tabindex]:not([tabindex="-1"])';

/** The dialog: a file, its title, one line on how the text is used, Add or Cancel. Gives back the row added, or null. */
function AddDialog({ onDone }: { onDone: (added: LibrarySource | null) => void }) {
  const client = useClient();
  const ids = useId();
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const filled = useRef("");
  const picker = useRef<HTMLInputElement>(null);
  const box = useRef<HTMLDivElement>(null);
  const choose = useRef<HTMLButtonElement>(null);

  useEffect(() => choose.current?.focus(), []);

  function pick(selected: File | null) {
    if (!selected) return;
    const problem = fileProblem(selected);
    if (picker.current) picker.current.value = "";
    if (problem) {
      setFile(null);
      return setError(problem);
    }
    setError("");
    setFile(selected);
    // The title follows the file until staff change it.
    if (!title.trim() || title === filled.current) {
      filled.current = titleFrom(selected.name);
      setTitle(filled.current);
    }
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    if (!file) return setError("Choose a file first.");
    if (!title.trim()) return setError("Give the document a title.");
    setBusy(true);
    setError("");
    try {
      onDone(await client.addLibraryDocument(title.replace(/\s+/g, " ").trim(), file));
    } catch (failure) {
      setError((failure as Error).message);
      setBusy(false);
    }
  }

  // Escape cancels; Tab stays inside the dialog.
  function keys_(e: KeyboardEvent<HTMLDivElement>) {
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      if (!busy) onDone(null);
      return;
    }
    if (e.key !== "Tab") return;
    const items = Array.from(box.current?.querySelectorAll<HTMLElement>(FOCUSABLE) ?? []);
    const first = items[0];
    const last = items[items.length - 1];
    if (e.shiftKey && document.activeElement === first) {
      e.preventDefault();
      last?.focus();
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault();
      first?.focus();
    }
  }

  return (
    <div
      className="lb-scrim"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget && !busy) onDone(null);
      }}
    >
      <div className="lb-dialog" role="dialog" aria-modal="true" aria-labelledby={`${ids}-h`} aria-describedby={`${ids}-note`} ref={box} onKeyDown={keys_}>
        <h2 id={`${ids}-h`}>Add document</h2>
        <form onSubmit={submit} noValidate>
          <div className="lb-dl-field" role="group" aria-labelledby={`${ids}-file`}>
            <span className="field-label" id={`${ids}-file`}>
              File
            </span>
            <div className="lb-file">
              <button type="button" className="btn btn-sm" ref={choose} disabled={busy} aria-describedby={`${ids}-file-d`} onClick={() => picker.current?.click()}>
                Choose file
              </button>
              <span className={`lb-file-d${file ? " is-chosen" : ""}`} id={`${ids}-file-d`}>
                {file ? (
                  <>
                    <span className="lb-file-n">{file.name}</span> <span className="num">{fileSize(file.size)}</span>
                  </>
                ) : (
                  ".docx or .txt, up to 5 MB"
                )}
              </span>
            </div>
            <input ref={picker} type="file" accept=".docx,.txt" hidden aria-label="File (.docx or .txt, up to 5 MB)" onChange={(e) => pick(e.target.files?.[0] ?? null)} />
          </div>
          <label className="field-label" htmlFor={`${ids}-title`}>
            Title
          </label>
          <input
            id={`${ids}-title`}
            className="input"
            type="text"
            value={title}
            maxLength={TITLE_MOST}
            autoComplete="off"
            disabled={busy}
            onChange={(e) => setTitle(e.target.value)}
          />
          <p className="lb-dl-note" id={`${ids}-note`}>
            {USED}
          </p>
          <p className="field-error lb-dl-error" role="alert">
            {error}
          </p>
          <div className="lb-dl-row">
            <button type="submit" className="btn btn-sm btn-primary" aria-busy={busy || undefined}>
              {busy ? "Adding…" : "Add"}
            </button>
            <button type="button" className="btn btn-sm" disabled={busy} onClick={() => onDone(null)}>
              Cancel
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

/** "Add document", at the top right of the Source library, and its dialog. The new row joins the list the page keeps
 * at once, and the list is asked for again behind it. `onAdded` is told of the row. */
export function AddDocument({ onAdded }: { onAdded: (row: LibrarySource) => void }) {
  const client = useClient();
  const [open, setOpen] = useState(false);
  const button = useRef<HTMLButtonElement>(null);
  useEffect(() => forgetPreviews(), []);
  return (
    <>
      <button type="button" className="btn btn-sm lb-add" ref={button} aria-haspopup="dialog" onClick={() => setOpen(true)}>
        <Icon name="plus" />
        Add document
      </button>
      {open && (
        <AddDialog
          onDone={(row) => {
            setOpen(false);
            if (!row) {
              button.current?.focus();
              return;
            }
            cacheOf(client).update<Library>(keys.library, (library) => ({
              ...library,
              sources: [...library.sources.filter((s) => s.source_id !== row.source_id), row],
            }));
            onAdded(row);
          }}
        />
      )}
    </>
  );
}

/** Remove, in a source's panel, for a document staff added: asked once, then gone from the list and from new drafts. */
export function RemoveAdded({ source, onRemoved }: { source: LibrarySource; onRemoved: () => void }) {
  const client = useClient();
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function remove() {
    setBusy(true);
    setError("");
    try {
      await client.removeLibraryDocument(source.source_id);
      const cache = cacheOf(client);
      cache.update<Library>(keys.library, (library) => ({ ...library, sources: library.sources.filter((s) => s.source_id !== source.source_id) }));
      cache.drop(keys.source(source.source_id));
      onRemoved();
    } catch (failure) {
      setError((failure as Error).message);
      setBusy(false);
    }
  }

  if (!asking)
    return (
      <div className="lb-remove">
        <button type="button" className="btn btn-sm" onClick={() => setAsking(true)}>
          Remove
        </button>
      </div>
    );
  return (
    <div className="confirm lb-remove-confirm" role="group" aria-label="Confirm removal">
      <p>Remove it from the library? Drafts that quoted it keep its words.</p>
      <div className="confirm-row">
        <button type="button" className="btn btn-sm btn-danger" autoFocus aria-busy={busy || undefined} onClick={remove}>
          {busy ? "Removing…" : "Remove"}
        </button>
        <button type="button" className="btn btn-sm btn-quiet" disabled={busy} onClick={() => setAsking(false)}>
          Keep
        </button>
      </div>
      {error && (
        <p className="field-error" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}
