// The request: one sentence is enough. It becomes the document's opening line when the draft starts. Everything
// it needs is inside the one box: notes and an older draft behind the +, the mode, and the Draft button.
import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import type { ModeId, ModelChoice, RunMode, StartRunInput } from "../api/types";
import { BrandMark, Icon } from "../components/Icon";
import { MenuButton } from "../components/MenuButton";
import { costShort } from "../lib/modes";

export const MAX_ATTACHMENT_BYTES = 5 * 1024 * 1024;

interface Props {
  models: ModelChoice[] | null;
  /** The modes in force; null while they load. When the server has none, the model menu is offered instead. */
  modes: RunMode[] | null;
  modesFailed?: boolean;
  mode: ModeId | null;
  onMode: (id: ModeId) => void;
  busy: boolean;
  error: string | null;
  onSubmit: (input: StartRunInput, modelLabel: string | null) => void;
}

/** "7¢ · Everyday use": a mode's cost and its one use, nothing else; the use alone when the cost is not known. */
export function modeFacts(m: Pick<RunMode, "about_cost_usd" | "line">): string {
  return [costShort(m.about_cost_usd), m.line].filter(Boolean).join(" · ");
}

/** "48 KB", "1.2 MB". */
function fileSize(bytes: number): string {
  return bytes >= 1_000_000 ? `${(bytes / 1_000_000).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1000))} KB`;
}

const Chevron = () => <Icon name="chevron" className="dd-chev" />;

/** The modes the server offers, by name; opened, each with its cost and its one use. `named` puts the word "Mode"
 * before the name, where the menu stands alone (the Procedures page) rather than inside the request box. */
export function ModeMenu({ modes, mode, onMode, named = false, className = "btn ask-choice" }: { modes: RunMode[]; mode: ModeId | null; onMode: (id: ModeId) => void; named?: boolean; className?: string }) {
  const current = modes.find((m) => m.id === mode) ?? modes.find((m) => m.default) ?? modes[0];
  const ids = useId();
  return (
    <MenuButton
      className={className}
      label={`Mode: ${current.name}`}
      menuLabel="Mode"
      face={
        <>
          {named && <span className="mode-k">Mode</span>}
          <span className={named ? "mode-v" : undefined}>{current.name}</span>
          <Chevron />
        </>
      }
    >
      {(close) => (
        <>
          <p className="dd-h" aria-hidden="true">
            Mode
          </p>
          {modes.map((m) => (
            <button
              key={m.id}
              type="button"
              role="menuitemradio"
              className="dd-i"
              aria-checked={m.id === current.id}
              aria-label={m.name}
              aria-describedby={`${ids}-${m.id}`}
              onClick={() => {
                onMode(m.id);
                close();
              }}
            >
              <Icon name="check" className="dd-tick" />
              <span className="dd-n">{m.name}</span>
              <span className="dd-d num" id={`${ids}-${m.id}`}>
                {modeFacts(m)}
              </span>
            </button>
          ))}
        </>
      )}
    </MenuButton>
  );
}

/** For a server without modes: the models answering now, the default first. */
function ModelMenu({ ordered, current, onPick }: { ordered: ModelChoice[]; current: ModelChoice; onPick: (id: string) => void }) {
  return (
    <MenuButton
      className="btn ask-choice"
      label={`Model: ${current.label}`}
      menuLabel="Model"
      face={
        <>
          <span>{current.label}</span>
          <Chevron />
        </>
      }
    >
      {(close) =>
        ordered.map((m) => (
          <button
            key={m.model_id}
            type="button"
            role="menuitemradio"
            className="dd-i"
            aria-checked={m.model_id === current.model_id}
            onClick={() => {
              onPick(m.model_id);
              close();
            }}
          >
            <Icon name="check" className="dd-tick" />
            <span className="dd-n">{m.label}</span>
            {m.default && <span className="dd-d">Default</span>}
          </button>
        ))
      }
    </MenuButton>
  );
}

export function Composer({ models, modes, modesFailed = false, mode, onMode, busy, error, onSubmit }: Props) {
  // With modes the mode decides the models; the model menu stays only for a server without modes.
  const byModel = modesFailed || (modes !== null && modes.length === 0);
  const [request, setRequest] = useState("");
  const [empty, setEmpty] = useState(false);
  const [notesOn, setNotesOn] = useState(false);
  const [notes, setNotes] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [fileError, setFileError] = useState("");
  const [chosen, setChosen] = useState<string | null>(null);
  const box = useRef<HTMLTextAreaElement>(null);
  const notesRef = useRef<HTMLTextAreaElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const ids = useId();
  // Picking Notes from the + menu opens the notes and puts the cursor in them, once they are drawn.
  const [askNotes, setAskNotes] = useState(0);
  useEffect(() => {
    if (askNotes) notesRef.current?.focus();
  }, [askNotes]);

  const ordered = models ? [...models].sort((a, b) => Number(b.default) - Number(a.default) || a.rank - b.rank) : [];
  const fallback = ordered.find((m) => m.default) ?? ordered[0];
  const current = ordered.find((m) => m.model_id === chosen) ?? fallback;

  function clearFile() {
    setFile(null);
    if (fileRef.current) fileRef.current.value = "";
  }

  function pickFile(selected: File | null) {
    setFileError("");
    if (!selected) return;
    if (!/\.(docx|txt)$/i.test(selected.name)) {
      clearFile();
      return setFileError("TraceBright reads .docx and .txt files only.");
    }
    if (selected.size > MAX_ATTACHMENT_BYTES) {
      clearFile();
      return setFileError("That file is larger than 5 MB. Paste the parts you need into the notes instead.");
    }
    setFile(selected);
  }

  function grow() {
    const el = box.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 220)}px`;
  }

  function submit(event?: FormEvent) {
    event?.preventDefault();
    if (busy) return;
    if (!request.trim()) {
      setEmpty(true);
      box.current?.focus();
      return;
    }
    onSubmit(
      {
        request,
        notes: notesOn ? notes : undefined,
        attachment: file,
        model: byModel && chosen && current && !current.default ? current.model_id : null,
        mode: byModel ? null : (mode ?? modes?.find((m) => m.default)?.id ?? null),
      },
      byModel ? (current?.model_id ?? null) : (modes?.find((m) => m.id === mode)?.setup.writer ?? null),
    );
  }

  const message = empty ? "Type the procedure you need first." : fileError || error;
  const extra = notesOn || file;
  return (
    <form className="composer" onSubmit={submit} noValidate>
      <h1 className="composer-h">
        <BrandMark className="composer-mark" />
        <label htmlFor={`${ids}-request`}>What procedure do you need?</label>
      </h1>
      <div className="ask-box">
        <textarea
          id={`${ids}-request`}
          ref={box}
          className="ask-req"
          name="request"
          rows={2}
          placeholder="Draft a procedure for…"
          autoComplete="off"
          spellCheck
          autoFocus
          value={request}
          aria-describedby={message ? `${ids}-error` : undefined}
          aria-invalid={empty || undefined}
          onChange={(e) => {
            setRequest(e.target.value);
            setEmpty(false);
            grow();
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              submit();
            }
          }}
        />
        {extra && (
          <div className="ask-extra">
            {notesOn && (
              <div className="ask-extra-row">
                <label htmlFor={`${ids}-notes`} className="ask-extra-l">
                  Notes
                </label>
                <textarea
                  id={`${ids}-notes`}
                  ref={notesRef}
                  className="ask-notes"
                  rows={2}
                  value={notes}
                  onChange={(e) => setNotes(e.target.value)}
                  placeholder="Who does the work, what to keep from before"
                />
                <button
                  type="button"
                  className="ask-x"
                  aria-label="Remove the notes"
                  onClick={() => {
                    setNotesOn(false);
                    setNotes("");
                    box.current?.focus();
                  }}
                >
                  <Icon name="close" />
                </button>
              </div>
            )}
            {file && (
              <div className="ask-extra-row">
                <span className="ask-extra-l">Older draft</span>
                <span className="ask-file">
                  <Icon name="section" />
                  <span className="ask-file-n">{file.name}</span>
                  <span className="num muted">{fileSize(file.size)}</span>
                </span>
                <button
                  type="button"
                  className="ask-x"
                  aria-label="Remove the older draft"
                  onClick={() => {
                    clearFile();
                    box.current?.focus();
                  }}
                >
                  <Icon name="close" />
                </button>
              </div>
            )}
          </div>
        )}
        <div className="ask-tools">
          <MenuButton
            className="btn btn-icon ask-add"
            label="Add notes or an older draft"
            title="Add notes or an older draft"
            menuLabel="Add"
            face={<Icon name="plus" />}
            foot="Public or synthetic data only"
          >
            {(close) => (
              <>
                <button
                  type="button"
                  role="menuitem"
                  className="dd-i"
                  aria-label="Notes"
                  aria-describedby={`${ids}-notes-d`}
                  onClick={() => {
                    close();
                    setNotesOn(true);
                    setAskNotes((n) => n + 1);
                  }}
                >
                  <Icon name="note" />
                  <span className="dd-n">Notes</span>
                  <span className="dd-d" id={`${ids}-notes-d`}>
                    Who does the work, what to keep
                  </span>
                </button>
                <button
                  type="button"
                  role="menuitem"
                  className="dd-i"
                  aria-label="Older draft"
                  aria-describedby={`${ids}-file-d`}
                  onClick={() => {
                    close();
                    fileRef.current?.click();
                  }}
                >
                  <Icon name="clip" />
                  <span className="dd-n">Older draft</span>
                  <span className="dd-d" id={`${ids}-file-d`}>
                    .docx or .txt, up to 5 MB
                  </span>
                </button>
              </>
            )}
          </MenuButton>
          {/* The modes the server offers, in its order and its words; with only one there is nothing to choose. */}
          {byModel ? (
            current ? (
              <ModelMenu ordered={ordered} current={current} onPick={setChosen} />
            ) : (
              <span className="skel skel-inline ask-choice-skel" aria-hidden="true" />
            )
          ) : modes === null ? (
            <span className="skel skel-inline ask-choice-skel" aria-hidden="true" />
          ) : (
            modes.length > 1 && <ModeMenu modes={modes} mode={mode} onMode={onMode} />
          )}
          <span className="ask-gap" />
          <button type="submit" className={`btn btn-primary ask-send${request.trim() ? "" : " is-idle"}`} aria-busy={busy || undefined}>
            {busy ? "Starting…" : "Draft"}
            <kbd aria-hidden="true">↵</kbd>
          </button>
        </div>
        <input
          ref={fileRef}
          type="file"
          accept=".docx,.txt"
          hidden
          aria-label="Older draft (.docx or .txt, up to 5 MB)"
          onChange={(e) => pickFile(e.target.files?.[0] ?? null)}
        />
      </div>
      <p className="composer-err" id={`${ids}-error`} role="alert">
        {message}
      </p>
    </form>
  );
}
